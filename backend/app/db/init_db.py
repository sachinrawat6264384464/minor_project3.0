from sqlalchemy.orm import Session
from app.db.session import engine
from app.models import Base, User
from app.core.security import get_password_hash
from sqlalchemy import text
from app.core.config import settings
import os
import secrets

def init_db(db: Session) -> None:
    # If using PostgreSQL / Neon, ensure pgvector extension and FTS migration are enabled
    if not settings.DATABASE_URL.startswith("sqlite"):
        try:
            from app.db.migrate_vector_fts import run_migration
            migration_res = run_migration()
            print("Vector & FTS Migration initialized on PostgreSQL / Neon:", migration_res.get("status"))
        except Exception as e:
            print(f"Vector/FTS migration note: {e}")

    # Create tables if not present
    Base.metadata.create_all(bind=engine)

    # Ensure Phase 1 PaperAnalysis migration & indexes exist
    try:
        from app.db.migrate_paper_analysis import run_paper_analysis_migration
        run_paper_analysis_migration()
    except Exception as e:
        print(f"PaperAnalysis migration note: {e}")

    # Ensure missing relational & composite B-tree indexes exist on existing tables
    try:
        from app.db.migrate_btree_indexes import run_btree_index_migration
        btree_res = run_btree_index_migration()
        print("B-tree index migration synchronized:", btree_res.get("indexes_ensured"))
    except Exception as e:
        print(f"B-tree index migration note: {e}")

    # Ensure DOI metadata & verification columns exist on papers table
    try:
        from app.db.migrate_doi_columns import run_doi_columns_migration
        doi_res = run_doi_columns_migration()
        print("DOI columns migration synchronized:", doi_res.get("columns_ensured"))
    except Exception as e:
        print(f"DOI columns migration note: {e}")

    # Ensure uploaded_files staging table exists
    try:
        from app.db.migrate_uploaded_files import run_uploaded_files_migration
        run_uploaded_files_migration()
    except Exception as e:
        print(f"uploaded_files migration note: {e}")

    # Ensure Layer 8 temporal version tables & columns exist
    try:
        from app.db.migrate_versions import run_versions_migration
        run_versions_migration()
    except Exception as e:
        print(f"versions migration note: {e}")

    # Ensure conversation management columns (pin, archive, lock, updated_at) exist
    try:
        from app.db.migrate_conversations import run_conversations_migration
        run_conversations_migration()
    except Exception as e:
        print(f"conversations migration note: {e}")

    # Safe schema migration for users table in Postgres / Neon
    if not settings.DATABASE_URL.startswith("sqlite"):
        try:
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS username VARCHAR;"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR DEFAULT 'researcher';"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER DEFAULT 0;"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMP WITH TIME ZONE;"))
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS preferences JSONB DEFAULT '{}'::jsonb;"))
                conn.commit()
                print("Users table RBAC columns synchronized on PostgreSQL.")
        except Exception as e:
            print(f"Schema synchronization note: {e}")

    # Seed demo user ONLY when DEMO_MODE is explicitly enabled
    if settings.DEMO_MODE:
        user = db.query(User).filter(User.email == "scholar@example.com").first()
        if not user:
            demo_password = os.getenv("DEMO_USER_PASSWORD") or secrets.token_urlsafe(16)
            demo_user = User(
                email="scholar@example.com",
                username="dralex",
                role="researcher",
                hashed_password=get_password_hash(demo_password),
                full_name="Dr. Alex Vance",
                is_active=True,
                is_superuser=False,
            )
            db.add(demo_user)
            db.commit()
