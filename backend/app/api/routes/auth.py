from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy import or_
from jose import jwt, JWTError
from datetime import datetime, timezone, timedelta
import uuid
import os
import secrets
from typing import Optional

from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.schemas.auth import UserCreate, UserResponse, Token, LoginRequest
from app.core.security import get_password_hash, verify_password, create_access_token, ALGORITHM
from app.core.config import settings

router = APIRouter()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False)

def get_current_user(db: Session = Depends(get_db), token: Optional[str] = Depends(oauth2_scheme)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Please sign in with valid credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if token:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
            user_id: Optional[str] = payload.get("sub")
            if not user_id:
                raise credentials_exception
        except JWTError:
            raise credentials_exception

        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise credentials_exception
        return user

    # Demo access is permitted ONLY when DEMO_MODE is explicitly enabled
    if settings.DEMO_MODE:
        scholar_user = db.query(User).filter(User.email == "scholar@example.com").first()
        if scholar_user and scholar_user.is_active:
            return scholar_user

        first_user = db.query(User).filter(User.is_active == True).first()
        if first_user:
            return first_user

        demo_password = os.getenv("DEMO_USER_PASSWORD") or secrets.token_urlsafe(16)
        new_user = User(
            id=str(uuid.uuid4()),
            email="scholar@example.com",
            username="scholar",
            role="researcher",
            full_name="Dr. Vance (Demo Researcher)",
            hashed_password=get_password_hash(demo_password),
            is_active=True,
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        return new_user

    raise credentials_exception

ALLOWED_RBAC_ROLES = {"researcher", "student", "faculty", "admin"}


def require_roles(*allowed_roles: str):
    """FastAPI RBAC dependency ensuring the authenticated user holds one of the allowed roles."""
    allowed = {r.lower() for r in allowed_roles}

    def _role_checker(current_user: User = Depends(get_current_user)) -> User:
        user_role = (current_user.role or "researcher").strip().lower()
        if not current_user.is_active or user_role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions for this resource.",
            )
        return current_user

    return _role_checker


def verify_project_ownership(db: Session, project_id: str, current_user: User) -> Project:
    """
    Verify RBAC role validity and strict per-user project ownership.
    Raises 403 for invalid/inactive role and 404 for non-existent or unauthorized projects
    to prevent cross-tenant resource enumeration.
    """
    user_role = (current_user.role or "researcher").strip().lower()
    if not current_user.is_active or user_role not in ALLOWED_RBAC_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Role authorization required for project access.",
        )

    project = db.query(Project).filter(
        Project.id == project_id,
        Project.user_id == current_user.id,
    ).first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project

def authenticate_and_verify_lockout(identifier: str, password: str, db: Session) -> User:
    """
    Authenticate candidate by email or username, with 3-attempt lockout (3 minutes) and bcrypt verification.
    """
    identifier_clean = identifier.strip().lower()
    user = db.query(User).filter(
        or_(
            User.email.ilike(identifier_clean),
            User.username.ilike(identifier_clean)
        )
    ).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Account not found in research database. Please create an account."
        )

    # Check 3-minute lockout timer
    now_utc = datetime.now(timezone.utc)
    if user.locked_until:
        locked_time = user.locked_until
        if locked_time.tzinfo is None:
            locked_time = locked_time.replace(tzinfo=timezone.utc)

        if locked_time > now_utc:
            remaining_seconds = int((locked_time - now_utc).total_seconds())
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Security Lockout Active: 3 failed attempts exceeded. Please wait {remaining_seconds} seconds before retrying."
            )

    # Verify encrypted password
    if not verify_password(password, user.hashed_password):
        user.failed_login_attempts = (user.failed_login_attempts or 0) + 1

        if user.failed_login_attempts >= 3:
            user.locked_until = now_utc + timedelta(minutes=3)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Security Alert: 3 consecutive failed login attempts detected. Rate limiting active: Account locked for 3 minutes."
            )

        db.commit()
        remaining_tries = 3 - user.failed_login_attempts
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Incorrect credentials. {remaining_tries} attempt(s) remaining before 3-minute security lockout."
        )

    # Success: reset attempts & lockout
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    return user

@router.post("/register", response_model=Token)
def register_user(user_in: UserCreate, db: Session = Depends(get_db)):
    """
    Register a candidate in DB with bcrypt-encrypted credentials and RBAC role.
    """
    raw_identifier = user_in.email.strip().lower()
    if "@" not in raw_identifier:
        email_clean = f"{raw_identifier}@scholar.local"
        default_username = raw_identifier
    else:
        email_clean = raw_identifier
        default_username = raw_identifier.split("@")[0]

    existing_email = db.query(User).filter(
        or_(
            User.email.ilike(email_clean),
            User.email.ilike(raw_identifier),
            User.username.ilike(raw_identifier)
        )
    ).first()
    if existing_email:
        raise HTTPException(status_code=400, detail="An account with this email/identifier already exists.")

    username_clean = (user_in.username or default_username).strip().lower()
    existing_username = db.query(User).filter(User.username.ilike(username_clean)).first()
    if existing_username:
        username_clean = f"{username_clean}_{uuid.uuid4().hex[:4]}"

    # Prevent privilege escalation by restricting registration role
    allowed_roles = {"researcher", "reviewer"}
    requested_role = (user_in.role or "researcher").strip().lower()
    safe_role = requested_role if requested_role in allowed_roles else "researcher"

    user = User(
        email=email_clean,
        username=username_clean,
        hashed_password=get_password_hash(user_in.password),
        full_name=user_in.full_name or username_clean,
        role=safe_role,
        failed_login_attempts=0
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access_token = create_access_token(subject=user.id)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user
    }

@router.post("/login/json", response_model=Token)
def login_json(data: LoginRequest, db: Session = Depends(get_db)):
    """
    Interactive Chatbot JSON Login endpoint with 3-attempt lockout and role-based response.
    """
    user = authenticate_and_verify_lockout(data.email_or_username, data.password, db)
    access_token = create_access_token(subject=user.id)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user
    }

@router.post("/login", response_model=Token)
def login_form(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """
    OAuth2 standard form-data login endpoint.
    """
    user = authenticate_and_verify_lockout(form_data.username, form_data.password, db)
    access_token = create_access_token(subject=user.id)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user
    }

@router.get("/check-user")
def check_user_exists(identifier: str, db: Session = Depends(get_db)):
    """
    Check if a candidate account exists in database before proceeding with login.
    Returns minimal fields to limit unauthenticated PII exposure.
    """
    clean_id = identifier.strip().lower()
    user = db.query(User).filter(
        or_(
            User.email.ilike(clean_id),
            User.username.ilike(clean_id)
        )
    ).first()
    if user:
        return {
            "exists": True,
            "full_name": user.full_name or user.username or "Researcher",
        }
    return {
        "exists": False,
        "detail": "No account found in database for the provided identifier."
    }

@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


DEFAULT_USER_PREFERENCES = {
    "response_mode": "balanced",
    "top_k": 5,
    "enable_precision_filter": True,
}


@router.get("/preferences")
def get_user_preferences(current_user: User = Depends(get_current_user)):
    prefs = dict(DEFAULT_USER_PREFERENCES)
    if isinstance(current_user.preferences, dict):
        prefs.update(current_user.preferences)
    return prefs


@router.put("/preferences")
def update_user_preferences(
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    prefs = dict(DEFAULT_USER_PREFERENCES)
    if isinstance(current_user.preferences, dict):
        prefs.update(current_user.preferences)

    mode = data.get("response_mode")
    if mode in ("balanced", "detailed"):
        prefs["response_mode"] = mode
    if "top_k" in data:
        try:
            k = int(data["top_k"])
            prefs["top_k"] = max(3, min(15, k))
        except (TypeError, ValueError):
            pass
    if "enable_precision_filter" in data:
        prefs["enable_precision_filter"] = bool(data["enable_precision_filter"])

    current_user.preferences = prefs
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return prefs
