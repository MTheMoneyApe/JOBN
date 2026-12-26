"use client";

import { useI18n } from "../_components/app-preferences-provider";
import { ProfileEditorPanel } from "../_components/profile-editor-panel";

export default function ProfilePage() {
  const { t } = useI18n();

  return (
    <div className="jobs-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("profile.kicker")}</p>
        <h1 id="profile-heading" tabIndex={-1}>
          {t("profile.title")}
        </h1>
        <p className="lede">{t("profile.subtitle")}</p>
      </header>
      <ProfileEditorPanel />
    </div>
  );
}
