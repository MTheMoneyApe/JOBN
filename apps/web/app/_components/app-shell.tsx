"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import type { MessageKey } from "../_lib/i18n";
import { useAppPreferences } from "./app-preferences-provider";

type NavKey =
  | "home"
  | "discover"
  | "matches"
  | "applications"
  | "documents"
  | "profile"
  | "inbox"
  | "aiEngine"
  | "settings";

type NavItem = {
  key: NavKey;
  href: string;
  labelKey: MessageKey;
  isActive: (normalizedPath: string) => boolean;
};

const NAV_ITEMS: readonly NavItem[] = [
  {
    key: "home",
    href: "/",
    labelKey: "nav.home",
    isActive: (norm) => norm === "/",
  },
  {
    key: "discover",
    href: "/jobs",
    labelKey: "nav.discover",
    isActive: (norm) => norm === "/jobs",
  },
  {
    key: "matches",
    href: "/matches",
    labelKey: "nav.matches",
    isActive: (norm) => norm === "/matches",
  },
  {
    key: "applications",
    href: "/applications",
    labelKey: "nav.applications",
    isActive: (norm) => norm === "/applications",
  },
  {
    key: "documents",
    href: "/documents",
    labelKey: "nav.documents",
    isActive: (norm) => norm === "/documents",
  },
  {
    key: "profile",
    href: "/profile",
    labelKey: "nav.profile",
    isActive: (norm) => norm === "/profile",
  },
  {
    key: "inbox",
    href: "/communications",
    labelKey: "nav.inbox",
    isActive: (norm) => norm === "/communications",
  },
  {
    key: "aiEngine",
    href: "/agent",
    labelKey: "nav.aiEngine",
    isActive: (norm) => norm === "/agent",
  },
  {
    key: "settings",
    href: "/settings",
    labelKey: "nav.settings",
    isActive: (norm) => norm === "/settings" || norm === "/licensing",
  },
];

function normalizePath(pathname: string | null): string {
  return (pathname ?? "/").replace(/\/+$/, "") || "/";
}

function NavIcon({ kind }: { kind: NavKey }) {
  const props = {
    width: 17,
    height: 17,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.9,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
    focusable: false,
  };

  switch (kind) {
    case "home":
      return (
        <svg {...props}>
          <path d="M3 10.5 12 3l9 7.5" />
          <path d="M5.5 9.5V20h13V9.5" />
        </svg>
      );
    case "discover":
      return (
        <svg {...props}>
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.8-3.8" />
        </svg>
      );
    case "matches":
      return (
        <svg {...props}>
          <path d="M12 3l2.6 5.4 6 .9-4.3 4.2 1 6-5.3-2.8-5.3 2.8 1-6L3.4 9.3l6-.9L12 3z" />
        </svg>
      );
    case "applications":
      return (
        <svg {...props}>
          <rect x="3" y="7" width="18" height="13" rx="2" />
          <path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
          <path d="M3 12h18" />
        </svg>
      );
    case "documents":
      return (
        <svg {...props}>
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
          <path d="M14 3v5h5" />
          <path d="M9 13h6" />
          <path d="M9 17h4" />
        </svg>
      );
    case "profile":
      return (
        <svg {...props}>
          <circle cx="12" cy="8" r="4" />
          <path d="M4.5 20a7.5 7.5 0 0 1 15 0" />
        </svg>
      );
    case "inbox":
      return (
        <svg {...props}>
          <rect x="3" y="5" width="18" height="14" rx="2" />
          <path d="m3 7 9 6 9-6" />
        </svg>
      );
    case "aiEngine":
      return (
        <svg {...props}>
          <rect x="7" y="7" width="10" height="10" rx="2" />
          <path d="M9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4" />
        </svg>
      );
    case "settings":
      return (
        <svg {...props}>
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.08a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
        </svg>
      );
  }
}

function MenuIcon() {
  return (
    <svg
      width={18}
      height={18}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M4 7h16" />
      <path d="M4 12h16" />
      <path d="M4 17h16" />
    </svg>
  );
}

function SidebarToggleIcon() {
  return (
    <svg
      width={18}
      height={18}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.9}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg
      width={18}
      height={18}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M6 6l12 12" />
      <path d="M18 6 6 18" />
    </svg>
  );
}

function SunIcon() {
  return (
    <svg
      width={17}
      height={17}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.9}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg
      width={17}
      height={17}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.9}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const norm = normalizePath(pathname);
  const { theme, toggleTheme, locale, setLocale, t } = useAppPreferences();

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [isNarrowViewport, setIsNarrowViewport] = useState(false);
  const mobileMenuButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const mediaQuery = window.matchMedia("(max-width: 56rem)");
    const syncViewport = () => {
      setIsNarrowViewport(mediaQuery.matches);
      if (!mediaQuery.matches) {
        setMobileNavOpen(false);
      }
    };
    syncViewport();
    mediaQuery.addEventListener("change", syncViewport);
    return () => mediaQuery.removeEventListener("change", syncViewport);
  }, []);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileNavOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMobileNavOpen(false);
        mobileMenuButtonRef.current?.focus();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileNavOpen]);

  const sidebarHidden = isNarrowViewport ? !mobileNavOpen : sidebarCollapsed;
  const isSettingsActive = norm === "/settings" || norm === "/licensing";
  const themeToggleLabel =
    theme === "dark" ? t("shell.switchToLight") : t("shell.switchToDark");

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        {t("shell.skipToContent")}
      </a>

      <header className="app-topbar">
        <div className="topbar-left">
          <button
            ref={mobileMenuButtonRef}
            type="button"
            className="topbar-btn topbar-menu-btn"
            aria-expanded={mobileNavOpen}
            aria-controls="app-sidebar"
            aria-label={mobileNavOpen ? t("shell.closeMenu") : t("shell.openMenu")}
            onClick={() => setMobileNavOpen((open) => !open)}
          >
            {mobileNavOpen ? <CloseIcon /> : <MenuIcon />}
          </button>

          <button
            type="button"
            className="topbar-btn topbar-collapse-btn"
            aria-expanded={!sidebarCollapsed}
            aria-controls="app-sidebar"
            aria-label={
              sidebarCollapsed ? t("shell.expandSidebar") : t("shell.collapseSidebar")
            }
            onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
          >
            <SidebarToggleIcon />
          </button>

          <Link className="brand" href="/">
            <span className="brand-mark" aria-hidden="true">
              J
            </span>
            <span>JOBN</span>
          </Link>
        </div>

        <div className="topbar-right">
          <div
            className="lang-switch"
            role="group"
            aria-label={t("shell.languageLabel")}
          >
            <button
              type="button"
              aria-pressed={locale === "es"}
              aria-label={t("shell.languageEs")}
              onClick={() => setLocale("es")}
            >
              ES
            </button>
            <button
              type="button"
              aria-pressed={locale === "en"}
              aria-label={t("shell.languageEn")}
              onClick={() => setLocale("en")}
            >
              EN
            </button>
          </div>

          <button
            type="button"
            className="topbar-btn"
            aria-label={themeToggleLabel}
            title={themeToggleLabel}
            onClick={toggleTheme}
          >
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </button>

          <Link
            className="topbar-settings"
            href="/settings"
            aria-label={t("shell.settings")}
            title={t("shell.settings")}
            data-active={isSettingsActive ? "true" : undefined}
          >
            <NavIcon kind="settings" />
            <span className="topbar-settings-label">{t("shell.settings")}</span>
          </Link>
        </div>
      </header>

      <div
        className="app-frame"
        data-sidebar-collapsed={sidebarCollapsed ? "true" : "false"}
        data-mobile-nav-open={mobileNavOpen ? "true" : "false"}
      >
        {mobileNavOpen ? (
          <button
            type="button"
            className="app-sidebar-backdrop"
            aria-label={t("shell.closeMenu")}
            tabIndex={-1}
            onClick={() => {
              setMobileNavOpen(false);
              mobileMenuButtonRef.current?.focus();
            }}
          />
        ) : null}

        <aside
          id="app-sidebar"
          className="app-sidebar"
          aria-hidden={sidebarHidden ? true : undefined}
          inert={sidebarHidden}
        >
          <div>
            <div className="sidebar-mobile-header">
              <span className="sidebar-mobile-title">{t("nav.ariaLabel")}</span>
              <button
                type="button"
                className="topbar-btn"
                aria-label={t("shell.closeMenu")}
                tabIndex={sidebarHidden ? -1 : undefined}
                onClick={() => {
                  setMobileNavOpen(false);
                  mobileMenuButtonRef.current?.focus();
                }}
              >
                <CloseIcon />
              </button>
            </div>

            <nav className="sidebar-nav" aria-label={t("nav.ariaLabel")}>
              {NAV_ITEMS.map((item) => {
                const active = item.isActive(norm);
                return (
                  <Link
                    key={item.key}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    tabIndex={sidebarHidden ? -1 : undefined}
                    onClick={() => setMobileNavOpen(false)}
                  >
                    <span className="sidebar-nav-icon" aria-hidden="true">
                      <NavIcon kind={item.key} />
                    </span>
                    <span className="sidebar-nav-label">{t(item.labelKey)}</span>
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="sidebar-footer">
            <div className="sidebar-privacy">
              <span className="sidebar-privacy-dot" aria-hidden="true" />
              <span>{t("shell.encryptedBadge")}</span>
            </div>
          </div>
        </aside>

        <main id="main-content" className="workspace-main" tabIndex={-1}>
          <div className="workspace-view">{children}</div>
        </main>
      </div>
    </div>
  );
}
