"use client";

import { useState } from "react";

import { useI18n } from "../_components/app-preferences-provider";
import { FactVaultQuestsPanel } from "../_components/fact-vault-quests-panel";
import { ProfileEditorPanel } from "../_components/profile-editor-panel";

type ProfileTab = "editor" | "vault";

export default function ProfilePage() {
  const { t } = useI18n();
  const [activeTab, setActiveTab] = useState<ProfileTab>("editor");

  return (
    <div className="jobs-shell">
      <header className="jobs-intro">
        <p className="eyebrow">{t("profile.kicker")}</p>
        <h1 id="profile-heading" tabIndex={-1}>
          {t("profile.title")}
        </h1>
        <p className="lede">{t("profile.subtitle")}</p>
      </header>

      <div className="discover-chips" role="tablist" aria-label={t("profile.title")}>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "editor"}
          className="discover-chip"
          onClick={() => setActiveTab("editor")}
        >
          {t("profile.tabEditor")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "vault"}
          className="discover-chip"
          onClick={() => setActiveTab("vault")}
        >
          {t("profile.tabVault")}
        </button>
      </div>

      {activeTab === "editor" ? <ProfileEditorPanel /> : <FactVaultQuestsPanel />}
    </div>
  );
}
