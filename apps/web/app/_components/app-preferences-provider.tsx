"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  translate,
  type Locale,
  type MessageKey,
  type ThemeMode,
} from "../_lib/i18n";

export type TranslateFn = (
  key: MessageKey,
  params?: Record<string, string | number>,
) => string;

export type AppPreferencesContextValue = {
  theme: ThemeMode;
  setTheme: (theme: ThemeMode) => void;
  toggleTheme: () => void;
  locale: Locale;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
  t: TranslateFn;
};

const DEFAULT_CONTEXT: AppPreferencesContextValue = {
  theme: "dark",
  setTheme: () => {},
  toggleTheme: () => {},
  locale: "es",
  setLocale: () => {},
  toggleLocale: () => {},
  t: (key, params) => translate("es", key, params),
};

const AppPreferencesContext =
  createContext<AppPreferencesContextValue>(DEFAULT_CONTEXT);

export function AppPreferencesProvider({
  children,
}: {
  children: ReactNode;
}) {
  const [theme, setTheme] = useState<ThemeMode>("dark");
  const [locale, setLocale] = useState<Locale>("es");

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  const toggleLocale = useCallback(() => {
    setLocale((current) => (current === "es" ? "en" : "es"));
  }, []);

  const t = useCallback<TranslateFn>(
    (key, params) => translate(locale, key, params),
    [locale],
  );

  const value = useMemo<AppPreferencesContextValue>(
    () => ({
      theme,
      setTheme,
      toggleTheme,
      locale,
      setLocale,
      toggleLocale,
      t,
    }),
    [theme, toggleTheme, locale, toggleLocale, t],
  );

  return (
    <AppPreferencesContext.Provider value={value}>
      {children}
    </AppPreferencesContext.Provider>
  );
}

export function useAppPreferences(): AppPreferencesContextValue {
  return useContext(AppPreferencesContext);
}

export function useI18n(): Pick<
  AppPreferencesContextValue,
  "locale" | "setLocale" | "t"
> {
  const { locale, setLocale, t } = useContext(AppPreferencesContext);
  return { locale, setLocale, t };
}
