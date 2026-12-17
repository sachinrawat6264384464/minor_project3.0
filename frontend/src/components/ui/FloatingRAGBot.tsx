"use client";

import { useState, useEffect, useRef } from "react";
import { apiRequest } from "@/lib/api";

export function renderChatMessageText(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-bold text-black">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="px-1.5 py-0.5 rounded bg-slate-100 border border-slate-200 font-mono text-[11px] text-black">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

export interface PasswordRequirement {
  id: string;
  label: string;
  detail: string;
  passed: boolean;
}

export const evaluatePasswordRequirements = (pwd: string): {
  isValid: boolean;
  passedCount: number;
  totalCount: number;
  requirements: PasswordRequirement[];
} => {
  const requirements: PasswordRequirement[] = [
    {
      id: "length",
      label: "Minimum 8 characters",
      detail: "Must be at least 8 characters long",
      passed: pwd.length >= 8,
    },
    {
      id: "uppercase",
      label: "At least one Uppercase letter (A-Z)",
      detail: "Capital letters like A, B, C...",
      passed: /[A-Z]/.test(pwd),
    },
    {
      id: "lowercase",
      label: "At least one Lowercase letter (a-z)",
      detail: "Small letters like a, b, c...",
      passed: /[a-z]/.test(pwd),
    },
    {
      id: "number",
      label: "At least one Number (0-9)",
      detail: "Numeric digits like 0, 1, 2...",
      passed: /[0-9]/.test(pwd),
    },
    {
      id: "special",
      label: "At least one Special character (!@#$%^&*)",
      detail: "Symbols like @, #, $, %, !, &",
      passed: /[!@#$%^&*()_+\-=\[\]{}|;:,.<>?~`\\/]/.test(pwd),
    },
  ];

  const passedCount = requirements.filter((r) => r.passed).length;
  const isValid = passedCount === requirements.length;
  return { isValid, passedCount, totalCount: requirements.length, requirements };
};

interface ChatMessage {
  id: string;
  sender: "bot" | "user";
  text: string;
  actionType?: "login_prompt" | "suggest_create" | "suggest_login" | "success" | "lockout" | "pwd_requirements";
  suggestedIdentifier?: string;
  pwdValidation?: PasswordRequirement[];
  timestamp: string;
}

type AuthStep = 
  | "idle"
  | "awaiting_login_id"
  | "awaiting_login_pwd"
  | "awaiting_reg_email"
  | "awaiting_reg_name"
  | "awaiting_reg_pwd";

export const openAuthConcierge = (mode: "login" | "register" = "login") => {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("open-auth-concierge", { detail: { mode } }));
  }
};

export default function FloatingRAGBot() {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "init-1",
      sender: "bot",
      text: "Hello! Welcome to **ResearchLens.ai**.\n\nChoose **Sign In** or **Create Account** below, or enter your **Email / Username and Password** directly (e.g. `email password`).",
      actionType: "login_prompt",
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    }
  ]);

  const [inputVal, setInputVal] = useState("");
  const [loading, setLoading] = useState(false);
  const [authStep, setAuthStep] = useState<AuthStep>("idle");
  const [pendingIdentifier, setPendingIdentifier] = useState("");
  const [pendingName, setPendingName] = useState("");
  const [pendingEmail, setPendingEmail] = useState("");

  // Rate Limiting & 3-Minute Lockout
  const [failedAttempts, setFailedAttempts] = useState(0);
  const [lockoutRemaining, setLockoutRemaining] = useState(0);

  // Toggle mask/unmask for password inputs
  const [maskPassword, setMaskPassword] = useState(true);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    if (isOpen) {
      scrollToBottom();
      inputRef.current?.focus();
    }
  }, [messages, isOpen, authStep]);

  // Listen for global open requests (from navbar buttons, hero CTA, etc.)
  useEffect(() => {
    const handleOpenAuth = (e: any) => {
      setIsOpen(true);
      const mode = e.detail?.mode || "login";
      if (mode === "login") {
        addBotMessage("**Sign In to ResearchLens.ai**\n\nPlease enter your registered **Email Address or Username**:");
        setAuthStep("awaiting_login_id");
      } else if (mode === "register") {
        addBotMessage("**Create ResearchLens.ai Account**\n\nPlease enter your **Email Address** to get started:");
        setAuthStep("awaiting_reg_email");
      }
      setTimeout(() => {
        inputRef.current?.focus();
      }, 150);
    };

    window.addEventListener("open-auth-concierge", handleOpenAuth);

    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const authParam = params.get("auth");
      if (authParam === "login" || authParam === "register") {
        handleOpenAuth({ detail: { mode: authParam } });
      }
    }

    return () => window.removeEventListener("open-auth-concierge", handleOpenAuth);
  }, []);

  // Sync lockout from localStorage
  useEffect(() => {
    const stored = localStorage.getItem("candidate_auth_lockout_until");
    if (stored) {
      const until = parseInt(stored, 10);
      const diff = Math.max(0, Math.ceil((until - Date.now()) / 1000));
      if (diff > 0) {
        setLockoutRemaining(diff);
        setFailedAttempts(3);
      } else {
        localStorage.removeItem("candidate_auth_lockout_until");
      }
    }
  }, []);

  // Lockout countdown timer
  useEffect(() => {
    if (lockoutRemaining <= 0) return;
    const interval = setInterval(() => {
      setLockoutRemaining((prev) => {
        if (prev <= 1) {
          localStorage.removeItem("candidate_auth_lockout_until");
          setFailedAttempts(0);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(interval);
  }, [lockoutRemaining]);

  const formatTimer = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
  };

  // Helper to append a bot message
  const addBotMessage = (
    text: string, 
    actionType?: ChatMessage["actionType"], 
    suggestedIdentifier?: string,
    pwdValidation?: PasswordRequirement[]
  ) => {
    setMessages((prev) => [
      ...prev,
      {
        id: `bot-${Date.now()}-${Math.random()}`,
        sender: "bot",
        text,
        actionType,
        suggestedIdentifier,
        pwdValidation,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);
  };

  // Check if an account exists in Neon DB
  const checkUserInDB = async (identifier: string): Promise<{ exists: boolean; full_name?: string; email?: string; role?: string }> => {
    try {
      const res = await apiRequest<{ exists: boolean; full_name?: string; email?: string; role?: string }>(
        `/auth/check-user?identifier=${encodeURIComponent(identifier.trim())}`
      );
      return res;
    } catch {
      return { exists: false };
    }
  };

  // Security guardrail check: forbid password extraction
  const checkPasswordLeakAttempt = (text: string) => {
    const clean = text.toLowerCase();
    const triggers = [
      "what is admin password", "tell me password", "kisi ka password",
      "give me password", "show password", "show user password",
      "kisi aur ka password", "kisi ka pass", "database password", "secret key"
    ];
    return triggers.some((t) => clean.includes(t));
  };

  // Extract one-shot username and password if user typed both together
  const parseOneShotCredentials = (text: string): { identifier: string; password: string } | null => {
    const clean = text.trim();
    const stripped = clean.replace(/^(login|sign in|signin|mera username|my credentials are)\s+/i, "");
    
    // Pattern 1: user: xyz pass: abc
    const labeledMatch = stripped.match(/(?:username|user|email)[:=]\s*([^\s]+)\s+(?:password|pass)[:=]\s*([^\s]+)/i);
    if (labeledMatch) {
      return { identifier: labeledMatch[1], password: labeledMatch[2] };
    }

    // Pattern 2: two words separated by space: "email/user password"
    const parts = stripped.split(/\s+/);
    if (parts.length === 2 && parts[0].length >= 3 && parts[1].length >= 3) {
      if (!["create", "sign", "new", "kese", "kaise", "nahi"].includes(parts[0].toLowerCase())) {
        return { identifier: parts[0], password: parts[1] };
      }
    }

    return null;
  };

  // Execute Login API Call against Neon DB
  const executeLogin = async (idToUse: string, pwdToUse: string) => {
    setLoading(true);
    try {
      const resp = await apiRequest<{ access_token: string; token_type: string; user: any }>("/auth/login/json", {
        method: "POST",
        body: JSON.stringify({
          email_or_username: idToUse.trim(),
          password: pwdToUse.trim()
        })
      });

      // Login Success!
      setFailedAttempts(0);
      localStorage.removeItem("candidate_auth_lockout_until");
      localStorage.setItem("token", resp.access_token);
      localStorage.setItem("user", JSON.stringify(resp.user));

      addBotMessage(
        `Authentication Successful!\n\nWelcome back, **${resp.user.full_name || resp.user.email}**!\n\nLogging you into your workspace now...`,
        "success"
      );

      setAuthStep("idle");

      setTimeout(() => {
        window.location.href = "/dashboard";
      }, 1200);

    } catch (err: any) {
      const errMsg = err.message || "";

      // Case: Account NOT in Database
      if (errMsg.includes("Account not found") || errMsg.includes("404")) {
        addBotMessage(
          `**No Account Found in Database!**\n\nNo candidate account exists for \`${idToUse}\` in the database.\n\nPlease create an account first:`,
          "suggest_create",
          idToUse
        );
        setPendingEmail(idToUse.includes("@") ? idToUse : "");
        setPendingName(!idToUse.includes("@") ? idToUse : "");
        setAuthStep("idle");
        return;
      }

      // Case: Rate Limit / Lockout
      if (errMsg.includes("429") || errMsg.includes("lockout") || errMsg.includes("Security Alert")) {
        const lockoutExpiry = Date.now() + 180 * 1000;
        localStorage.setItem("candidate_auth_lockout_until", lockoutExpiry.toString());
        setLockoutRemaining(180);
        setFailedAttempts(3);
        addBotMessage(
          `**Security Lockout Activated!**\n\n3 consecutive failed login attempts detected. Rate limiting has locked authentication for **3 minutes** (180s). Please wait for the timer to expire.`,
          "lockout"
        );
        setAuthStep("idle");
        return;
      }

      // Case: Incorrect Password
      const newAttempts = failedAttempts + 1;
      setFailedAttempts(newAttempts);

      if (newAttempts >= 3) {
        const lockoutExpiry = Date.now() + 180 * 1000;
        localStorage.setItem("candidate_auth_lockout_until", lockoutExpiry.toString());
        setLockoutRemaining(180);
        addBotMessage(
          `**Maximum Attempts Exceeded!**\n\nYou have entered an incorrect password 3 times. Your account has been temporarily locked for **3 minutes**.`,
          "lockout"
        );
        setAuthStep("idle");
      } else {
        const triesLeft = 3 - newAttempts;
        addBotMessage(
          `**Incorrect Password!**\n\nPassword did not match. You have **${triesLeft} attempt(s)** remaining before a 3-minute lockout.\n\nPlease enter the correct password for \`${idToUse}\`:`
        );
        setPendingIdentifier(idToUse);
        setAuthStep("awaiting_login_pwd");
      }
    } finally {
      setLoading(false);
    }
  };

  // Execute Register API Call against Neon DB
  const executeRegister = async (name: string, email: string, pwd: string) => {
    setLoading(true);
    try {
      const cleanEmail = email.trim().toLowerCase();
      const finalEmail = cleanEmail.includes("@") ? cleanEmail : `${cleanEmail}@scholar.local`;
      const finalUsername = name.trim().toLowerCase().replace(/\s+/g, "_") || cleanEmail.split("@")[0];

      const resp = await apiRequest<{ access_token: string; token_type: string; user: any }>("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          full_name: name.trim() || finalUsername,
          username: finalUsername,
          email: finalEmail,
          password: pwd.trim(),
          role: "researcher"
        })
      });

      // Register Success! Save token and launch dashboard
      localStorage.setItem("token", resp.access_token);
      localStorage.setItem("user", JSON.stringify(resp.user));

      addBotMessage(
        `Account Created Successfully!\n\nWelcome, **${resp.user.full_name}**!\nYour account is secured and ready.\n\nLaunching your workspace...`,
        "success"
      );

      setAuthStep("idle");

      setTimeout(() => {
        window.location.href = "/dashboard";
      }, 1200);

    } catch (err: any) {
      addBotMessage(`**Registration Failed:** ${err.message || "Failed to create account"}.\n\nTry entering a different email:`);
      setAuthStep("awaiting_reg_email");
    } finally {
      setLoading(false);
    }
  };

  // Main chat message submission handler
  const handleSend = async (customText?: string) => {
    const rawText = (customText || inputVal).trim();
    if (!rawText || loading) return;

    // Check 3-minute lockout
    if (lockoutRemaining > 0) {
      addBotMessage(`**Account Locked!** Please wait **${formatTimer(lockoutRemaining)}** before making another attempt.`);
      setInputVal("");
      return;
    }

    // Add user message to stream
    setMessages((prev) => [
      ...prev,
      {
        id: `user-${Date.now()}`,
        sender: "user",
        text: (authStep === "awaiting_login_pwd" || authStep === "awaiting_reg_pwd") && maskPassword
          ? "••••••••"
          : rawText,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);

    setInputVal("");

    // 1. Check Security Guardrail: forbid asking for passwords
    if (checkPasswordLeakAttempt(rawText)) {
      addBotMessage(
        "**Security Guardrail Enforced:**\n\nUser passwords and authentication credentials are securely encrypted under workspace isolation. System policy strictly prohibits disclosing credentials or private account data."
      );
      return;
    }

    const lower = rawText.toLowerCase();

    // 2. Check if user typed direct one-shot credentials: e.g. "scholar@example.com pass123"
    const oneShot = parseOneShotCredentials(rawText);
    if (oneShot && authStep === "idle") {
      setLoading(true);
      addBotMessage(`Checking database for \`${oneShot.identifier}\`...`);
      // First check if user exists in database!
      const userCheck = await checkUserInDB(oneShot.identifier);
      if (!userCheck.exists) {
        setLoading(false);
        addBotMessage(
          `**No Account Found in Database!**\n\nNo candidate account found for \`${oneShot.identifier}\` in the database.\n\nPlease create an account first:`,
          "suggest_create",
          oneShot.identifier
        );
        return;
      }
      // User exists, proceed with password verification
      await executeLogin(oneShot.identifier, oneShot.password);
      return;
    }

    // 3. User says "login" or wants to start login flow
    if (lower === "login" || lower === "sign in" || lower === "signin" || lower === "log in") {
      addBotMessage("Please enter your registered **Email Address or Username**:");
      setAuthStep("awaiting_login_id");
      return;
    }

    // 4. User says "register" or "create account"
    if (lower === "register" || lower === "signup" || lower === "sign up" || lower === "create account" || lower === "account banana hai") {
      addBotMessage("Let's create your account! Please enter your **Email Address**:");
      setAuthStep("awaiting_reg_email");
      return;
    }

    // 5. User accepts recommended account creation ("yes", "ha", "create")
    if ((lower === "yes" || lower === "ha" || lower === "haan" || lower === "create" || lower.includes("account bana")) && authStep === "idle") {
      addBotMessage("Great! What is your **Email Address**?");
      setAuthStep("awaiting_reg_email");
      return;
    }

    // 6. If user enters an email address directly while idle, verify it in DB immediately
    if (authStep === "idle" && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(rawText)) {
      setLoading(true);
      addBotMessage(`Checking database for \`${rawText}\`...`);
      const check = await checkUserInDB(rawText);
      setLoading(false);

      if (!check.exists) {
        addBotMessage(
          `**No Account Found**\n\n\`${rawText}\` is not registered yet. Click below to create an account with this email, or sign in with another account:`,
          "suggest_create",
          rawText
        );
        return;
      }

      setPendingIdentifier(rawText);
      addBotMessage(`Account found for **${check.full_name || rawText}**!\n\nPlease enter your **Password**:`);
      setAuthStep("awaiting_login_pwd");
      return;
    }

    // =========================================================================
    // STEP-BY-STEP CONVERSATION FLOW WITH MANDATORY DATABASE PRE-CHECK
    // =========================================================================

    // LOGIN STEP 1: User provides Username/Email
    if (authStep === "awaiting_login_id") {
      setLoading(true);
      addBotMessage(`Checking database for \`${rawText}\`...`);
      const check = await checkUserInDB(rawText);
      setLoading(false);

      if (!check.exists) {
        // STRICT USER REQUIREMENT: IF NOT IN DATABASE, DO NOT ASK PASSWORD!
        addBotMessage(
          `**No Account Found in Database!**\n\nNo candidate account exists for \`${rawText}\` in the database.\n\nPlease create an account first or try with your registered email:`,
          "suggest_create",
          rawText
        );
        setAuthStep("idle");
        return;
      }

      // Candidate exists in Neon DB -> Now ask for password
      setPendingIdentifier(rawText);
      addBotMessage(`Account found for **${check.full_name || rawText}**!\n\nPlease enter your **Password**:`);
      setAuthStep("awaiting_login_pwd");
      return;
    }

    // LOGIN STEP 2: User provides Password
    if (authStep === "awaiting_login_pwd") {
      const id = pendingIdentifier;
      addBotMessage(`Verifying credentials for \`${id}\`...`);
      await executeLogin(id, rawText);
      return;
    }

    // REGISTRATION STEP 1: User provides Email
    if (authStep === "awaiting_reg_email") {
      setLoading(true);
      addBotMessage(`Checking if \`${rawText}\` is already registered...`);
      const check = await checkUserInDB(rawText);
      setLoading(false);

      if (check.exists) {
        addBotMessage(
          `Email \`${rawText}\` already exists in the database!\n\nYou can log in directly using this account:`,
          "suggest_login",
          rawText
        );
        setPendingIdentifier(rawText);
        setAuthStep("awaiting_login_pwd");
        return;
      }

      setPendingEmail(rawText);
      addBotMessage(`Email verified! Now please enter your **Full Name / Username**:`);
      setAuthStep("awaiting_reg_name");
      return;
    }

    // REGISTRATION STEP 2: User provides Name
    if (authStep === "awaiting_reg_name") {
      setPendingName(rawText);
      addBotMessage(
        `Thanks, **${rawText}**! Now choose a secure **Password**.\n\n**Password Policy Requirements:**\n• Minimum **8 characters**\n• At least one **Uppercase letter (A-Z)**\n• At least one **Lowercase letter (a-z)**\n• At least one **Numeric digit (0-9)**\n• At least one **Special character (!@#$%^&*)**`
      );
      setAuthStep("awaiting_reg_pwd");
      return;
    }

    // REGISTRATION STEP 3: User provides Password
    if (authStep === "awaiting_reg_pwd") {
      const pwdEval = evaluatePasswordRequirements(rawText);
      if (!pwdEval.isValid) {
        addBotMessage(
          `**Password Requirements Not Met!** (${pwdEval.passedCount}/${pwdEval.totalCount} criteria satisfied)\n\nYour password must fulfill the security policy to ensure your candidate data is safeguarded. Please check the requirements below and try again:`,
          "pwd_requirements",
          undefined,
          pwdEval.requirements
        );
        setInputVal("");
        return;
      }

      addBotMessage(`Securing password & setting up your workspace...`);
      await executeRegister(pendingName || "Candidate Researcher", pendingEmail, rawText);
      return;
    }

    // General Fallback with clickable Sign In & Create Account buttons
    addBotMessage(
      "Choose an option below to **Sign In** or **Create Account**, or type your `email password` directly.",
      "login_prompt"
    );
  };

  // Start login flow directly from clickable button
  const handleStartLoginClick = () => {
    addBotMessage("Please enter your registered **Email Address or Username**:");
    setAuthStep("awaiting_login_id");
    setTimeout(() => inputRef.current?.focus(), 80);
  };

  // Start registration flow with a pre-suggested email/username
  const handleStartRegisterWithSuggested = (suggestedId?: string) => {
    if (suggestedId && suggestedId.includes("@")) {
      setPendingEmail(suggestedId);
      addBotMessage(`Creating account for \`${suggestedId}\`.\n\nPlease enter your **Full Name / Username**:`);
      setAuthStep("awaiting_reg_name");
    } else {
      addBotMessage("Let's create your account! Please enter your **Email Address**:");
      setAuthStep("awaiting_reg_email");
    }
    setTimeout(() => inputRef.current?.focus(), 80);
  };

  const resetChat = () => {
    setAuthStep("idle");
    setPendingIdentifier("");
    setPendingName("");
    setPendingEmail("");
    setMessages([
      {
        id: "reset-init",
        sender: "bot",
        text: "Chat reset! Choose **Sign In** or **Create Account** below, or enter your **Email / Username and Password** directly:",
        actionType: "login_prompt",
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      }
    ]);
  };

  return (
    <>
      {/* Floating Corner Trigger Button (Compact orb on mobile to prevent overlapping centered pills) */}
      <div className="fixed bottom-[max(0.875rem,env(safe-area-inset-bottom))] right-3.5 sm:bottom-6 sm:right-6 z-50">
        {!isOpen && (
          <button
            type="button"
            aria-label="Open Auth Concierge"
            onClick={() => setIsOpen(true)}
            className="group w-12 h-12 sm:w-auto sm:h-auto p-0 sm:px-4 sm:py-3 bg-black/95 hover:bg-neutral-900 text-white border border-white/35 rounded-full sm:rounded-2xl shadow-[0_0_24px_rgba(255,255,255,0.25)] hover:shadow-[0_0_40px_rgba(255,255,255,0.5)] transition-all duration-300 flex items-center justify-center sm:justify-start gap-2 sm:gap-3 font-sans backdrop-blur-md"
          >
            <div className="relative">
              <div className="w-8 h-8 rounded-full sm:rounded-xl bg-white text-black flex items-center justify-center font-black text-xs shadow-[0_0_15px_rgba(255,255,255,0.7)]">
                AI
              </div>
              <span className="absolute -top-0.5 -right-0.5 sm:-top-1 sm:-right-1 w-2.5 h-2.5 rounded-full bg-emerald-400 ring-2 ring-black animate-pulse" />
            </div>
            <div className="hidden sm:block text-left">
              <p className="font-extrabold text-xs tracking-wider uppercase text-white flex items-center gap-1.5">
                Auth Concierge <span className="text-[10px] px-1.5 py-0.2 bg-white/20 text-white rounded font-mono">LOGIN / SIGNUP</span>
              </p>
              <p className="text-[10px] text-neutral-400 font-mono mt-0.5">CHAT TO ACCESS YOUR PANEL</p>
            </div>
          </button>
        )}
      </div>

      {/* Pure Conversational Chatbot Drawer */}
      {isOpen && (
        <div className="fixed bottom-[max(0.75rem,env(safe-area-inset-bottom))] right-3 left-3 sm:left-auto sm:right-6 sm:bottom-6 z-50 w-auto sm:w-[440px] max-w-[460px] bg-white border border-slate-200 rounded-2xl shadow-[0_20px_60px_rgba(15,23,42,0.25)] flex flex-col h-[80dvh] max-h-[calc(100dvh-1.5rem)] sm:h-[78dvh] sm:max-h-[600px] font-sans overflow-hidden transition-all duration-300 text-black">
          
          {/* Header */}
          <div className="p-4 bg-white border-b border-slate-200 flex items-center justify-between">
            <div>
              <h3 className="font-extrabold text-xs uppercase text-black tracking-wide">ResearchLens Auth Concierge</h3>
              <p className="text-[10px] uppercase text-slate-600 font-mono">
                Secure Workspace Access
              </p>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                onClick={resetChat}
                className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 text-[10px] font-semibold transition border border-slate-200"
              >
                Reset
              </button>
              <button
                onClick={() => setIsOpen(false)}
                className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 text-[10px] font-semibold transition border border-slate-200"
              >
                Close
              </button>
            </div>
          </div>

          {/* Rate Limit Lockout Active Banner */}
          {lockoutRemaining > 0 && (
            <div className="mx-3 mt-3 p-3 rounded-xl bg-amber-50 border border-amber-300 text-black text-xs flex items-center justify-between gap-2 animate-pulse">
              <div>
                <p className="font-bold text-black">Security Lockout Active</p>
                <p className="text-[10px] text-amber-800">3 failed attempts. Rate limited.</p>
              </div>
              <div className="px-2.5 py-1 bg-amber-400 text-black font-mono font-black text-xs rounded-lg">
                {formatTimer(lockoutRemaining)}
              </div>
            </div>
          )}

          {/* Chat Messages Stream (Pure Conversational Auth) */}
          <div className="flex-1 overflow-y-auto p-4 space-y-3.5 text-xs text-black bg-white">
            {messages.map((m) => (
              <div
                key={m.id}
                className={`flex flex-col ${m.sender === "user" ? "items-end" : "items-start"}`}
              >
                <div
                  className={`p-3.5 max-w-[88%] leading-relaxed rounded-2xl text-xs transition-all ${
                    m.sender === "user"
                      ? "bg-slate-100 text-black font-semibold border border-slate-300 shadow-sm rounded-br-none"
                      : "bg-white text-black border border-slate-200 shadow-sm rounded-bl-none"
                  }`}
                >
                  <p className="whitespace-pre-line text-xs font-sans leading-relaxed text-black">
                    {renderChatMessageText(m.text)}
                  </p>

                  {/* Interactive Action Chips inside Bot Messages */}
                  {m.actionType === "login_prompt" && (
                    <div className="mt-3 pt-2.5 border-t border-slate-200 flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={handleStartLoginClick}
                        className="px-3.5 py-2 rounded-xl bg-black text-white font-bold text-xs hover:bg-slate-800 transition shadow-sm cursor-pointer"
                      >
                        Sign In
                      </button>
                      <button
                        type="button"
                        onClick={() => handleStartRegisterWithSuggested()}
                        className="px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-900 font-bold text-xs border border-slate-300 transition shadow-sm cursor-pointer"
                      >
                        Create Account
                      </button>
                    </div>
                  )}

                  {/* Suggest Create Account Button (when user is not in database) */}
                  {m.actionType === "suggest_create" && (
                    <div className="mt-3 pt-2.5 border-t border-slate-200 flex flex-wrap items-center gap-2">
                      <button
                        onClick={() => handleStartRegisterWithSuggested(m.suggestedIdentifier)}
                        className="px-3.5 py-2 rounded-lg bg-emerald-600 text-white font-extrabold text-[11px] font-mono hover:bg-emerald-700 transition shadow-sm"
                      >
                        Create Account Now
                      </button>

                      <button
                        onClick={() => {
                          addBotMessage("Okay, please enter your registered username or email:");
                          setAuthStep("awaiting_login_id");
                        }}
                        className="px-3 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-black border border-slate-300 font-mono text-[10px]"
                      >
                        Try Different Login
                      </button>
                    </div>
                  )}

                  {/* Suggest Login Button (when email is already registered) */}
                  {m.actionType === "suggest_login" && (
                    <div className="mt-3 pt-2.5 border-t border-slate-200 flex items-center gap-2">
                      <button
                        onClick={() => {
                          setPendingIdentifier(m.suggestedIdentifier || "");
                          addBotMessage(`Enter password for \`${m.suggestedIdentifier}\`:`);
                          setAuthStep("awaiting_login_pwd");
                        }}
                        className="px-3.5 py-2 rounded-lg bg-black text-white font-extrabold text-[11px] font-mono hover:bg-slate-800 transition shadow-sm"
                      >
                        Enter Password & Log In
                      </button>
                    </div>
                  )}

                  {/* Password Security Requirements Checklist (when requirements not met) */}
                  {m.pwdValidation && m.pwdValidation.length > 0 && (
                    <div className="mt-3 pt-2.5 border-t border-slate-200 space-y-2">
                      <div className="text-[11px] font-mono font-semibold text-black flex items-center justify-between">
                        <span className="text-amber-700">Password Security Checklist</span>
                        <span className="text-[10px] text-slate-600 font-mono">
                          {m.pwdValidation.filter((r) => r.passed).length}/{m.pwdValidation.length} Satisfied
                        </span>
                      </div>

                      <div className="space-y-1.5">
                        {m.pwdValidation.map((req) => (
                          <div
                            key={req.id}
                            className={`p-2.5 rounded-xl border text-[11px] flex items-center justify-between gap-2.5 transition-all ${
                              req.passed
                                ? "bg-emerald-50 border-emerald-200 text-black"
                                : "bg-rose-50 border-rose-200 text-black font-medium"
                            }`}
                          >
                            <div className="flex-1 leading-tight">
                              <span className="font-semibold text-black">{req.label}</span>
                              <span className="block text-[9.5px] text-slate-600 font-mono mt-0.5">{req.detail}</span>
                            </div>
                            <span
                              className={`text-[9px] font-mono font-extrabold px-1.5 py-0.5 rounded uppercase tracking-wider ${
                                req.passed
                                  ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                                  : "bg-rose-100 text-rose-800 border border-rose-300"
                              }`}
                            >
                              {req.passed ? "PASSED" : "REQUIRED"}
                            </span>
                          </div>
                        ))}
                      </div>

                      <div className="mt-2 p-2.5 rounded-xl bg-slate-50 border border-slate-200 text-[10.5px] text-black font-mono leading-relaxed">
                        <span className="text-black font-bold">Strong Password Examples:</span>
                        <div className="mt-1 flex flex-wrap gap-1.5">
                          <code className="text-black bg-white px-2 py-0.5 rounded border border-slate-300">Scholar@2025</code>
                          <code className="text-black bg-white px-2 py-0.5 rounded border border-slate-300">Secure#Pass89</code>
                          <code className="text-black bg-white px-2 py-0.5 rounded border border-slate-300">Research!9090</code>
                        </div>
                      </div>
                    </div>
                  )}
                </div>

                <span className="text-[9px] text-slate-500 font-mono mt-1 px-1">
                  {m.timestamp}
                </span>
              </div>
            ))}

            {loading && (
              <div className="text-xs text-black font-mono animate-pulse bg-slate-100 p-2.5 rounded-xl border border-slate-200 max-w-[75%]">
                Checking account...
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Conversational Context Helper Bar */}
          <div className="px-4 py-2 bg-slate-50 border-t border-slate-200 flex items-center justify-between gap-2 text-[11px] font-sans text-slate-700">
            <span className="truncate">
              {authStep === "awaiting_login_id" && "Step 1: Enter your email or username"}
              {authStep === "awaiting_login_pwd" && `Enter password for ${pendingIdentifier}`}
              {authStep === "awaiting_reg_email" && "Step 1: Enter your email address"}
              {authStep === "awaiting_reg_name" && "Step 2: Enter your full name"}
              {authStep === "awaiting_reg_pwd" && "Step 3: Choose a strong password"}
              {authStep === "idle" && "Quick actions:"}
            </span>

            {authStep === "idle" && (
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={handleStartLoginClick}
                  className="px-2.5 py-1 rounded-lg bg-black hover:bg-slate-800 text-white text-[10px] font-bold transition cursor-pointer"
                >
                  Sign In
                </button>
                <button
                  type="button"
                  onClick={() => handleStartRegisterWithSuggested()}
                  className="px-2.5 py-1 rounded-lg bg-white hover:bg-slate-100 text-slate-900 border border-slate-300 text-[10px] font-bold transition cursor-pointer"
                >
                  Create Account
                </button>
              </div>
            )}

            {(authStep === "awaiting_login_pwd" || authStep === "awaiting_reg_pwd") && (
              <button
                type="button"
                onClick={() => setMaskPassword(!maskPassword)}
                className="text-slate-700 hover:text-black shrink-0 ml-2 font-semibold"
              >
                {maskPassword ? "Show" : "Mask"}
              </button>
            )}
          </div>

          {/* Live Interactive Password Checklist Bar while candidate is typing */}
          {authStep === "awaiting_reg_pwd" && (
            <div className="px-3.5 py-2.5 bg-white border-t border-slate-200 text-black">
              <div className="flex items-center justify-between text-[10.5px] font-mono mb-2">
                <span className="text-black font-bold">Password Strength & Rules:</span>
                <span
                  className={`font-black text-[11px] px-2 py-0.5 rounded border ${
                    evaluatePasswordRequirements(inputVal).isValid
                      ? "bg-emerald-50 border-emerald-300 text-emerald-800"
                      : "bg-amber-50 border-amber-300 text-amber-800"
                  }`}
                >
                  {evaluatePasswordRequirements(inputVal).passedCount}/5 Criteria Met
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {evaluatePasswordRequirements(inputVal).requirements.map((req) => (
                  <span
                    key={req.id}
                    className={`px-2 py-1 rounded-lg text-[9.5px] font-mono border transition-all ${
                      req.passed
                        ? "bg-emerald-50 border-emerald-300 text-emerald-800 font-bold"
                        : inputVal.length > 0
                        ? "bg-rose-50 border-rose-300 text-rose-800"
                        : "bg-slate-50 border-slate-200 text-black"
                    }`}
                  >
                    {req.id === "length" && "8+ Chars"}
                    {req.id === "uppercase" && "A-Z (Caps)"}
                    {req.id === "lowercase" && "a-z (Small)"}
                    {req.id === "number" && "0-9 (Digit)"}
                    {req.id === "special" && "Symbol (!@#)"}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Input Footer */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            className="p-3 bg-white border-t border-slate-200 flex gap-2"
          >
            <input
              ref={inputRef}
              type={(authStep === "awaiting_login_pwd" || authStep === "awaiting_reg_pwd") && maskPassword ? "password" : "text"}
              value={inputVal}
              onChange={(e) => setInputVal(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
                  e.stopPropagation();
                  e.currentTarget.select();
                }
              }}
              disabled={lockoutRemaining > 0 || loading}
              placeholder={
                lockoutRemaining > 0
                  ? `Locked (${formatTimer(lockoutRemaining)} remaining)...`
                  : authStep === "awaiting_login_id"
                  ? "Enter registered email or username..."
                  : authStep === "awaiting_login_pwd"
                  ? "Enter your password..."
                  : authStep === "awaiting_reg_email"
                  ? "Enter your email address..."
                  : authStep === "awaiting_reg_name"
                  ? "Enter your full name / username..."
                  : authStep === "awaiting_reg_pwd"
                  ? "Set a password..."
                  : "Enter email, or 'email password'..."
              }
              className="flex-1 min-w-0 px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm sm:text-xs outline-none text-black focus:border-black transition font-sans placeholder:text-slate-400 disabled:opacity-50"
            />
            {inputVal.trim() && !(maskPassword && (authStep === "awaiting_login_pwd" || authStep === "awaiting_reg_pwd")) && (
              <button
                type="button"
                onClick={() => {
                  inputRef.current?.select();
                  void navigator.clipboard.writeText(inputVal);
                }}
                title="Select and copy input"
                className="px-2.5 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-bold text-[10px] rounded-xl border border-slate-200 transition shrink-0"
              >
                Copy
              </button>
            )}
            <button
              type="submit"
              disabled={loading || !inputVal.trim() || lockoutRemaining > 0}
              className="px-4 py-2.5 bg-black hover:bg-slate-800 text-white font-extrabold uppercase text-xs rounded-xl transition shadow-sm disabled:opacity-40 disabled:cursor-not-allowed"
            >
              Send
            </button>
          </form>
        </div>
      )}
    </>
  );
}
