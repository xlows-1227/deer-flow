"use client";

import {
  BellIcon,
  BotIcon,
  BrainIcon,
  DatabaseIcon,
  PaletteIcon,
  PlugIcon,
  ScrollTextIcon,
  SparklesIcon,
  TicketIcon,
  UserIcon,
  UsersIcon,
} from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { AccountSettingsPage } from "@/components/workspace/settings/account-settings-page";
import { AppearanceSettingsPage } from "@/components/workspace/settings/appearance-settings-page";
import { ConnectorSettingsPage } from "@/components/workspace/settings/connector-settings-page";
import { InviteCodeSettingsPage } from "@/components/workspace/settings/invite-code-settings-page";
import { LogViewerSettingsPage } from "@/components/workspace/settings/log-viewer-settings-page";
import { MemorySettingsPage } from "@/components/workspace/settings/memory-settings-page";
import { ModelSettingsPage } from "@/components/workspace/settings/model-settings-page";
import { NotificationSettingsPage } from "@/components/workspace/settings/notification-settings-page";
import {
  createSettingsDialogSlotStore,
  SettingsDialogSlotHost,
  SettingsDialogSlotProvider,
} from "@/components/workspace/settings/settings-dialog-slots";
import { SkillSettingsPage } from "@/components/workspace/settings/skill-settings-page";
import { ToolSettingsPage } from "@/components/workspace/settings/tool-settings-page";
import { UserManagementSettingsPage } from "@/components/workspace/settings/user-management-settings-page";
import { useAuth } from "@/core/auth/AuthProvider";
import { isAdminUser } from "@/core/auth/types";
import { useI18n } from "@/core/i18n/hooks";
import { cn } from "@/lib/utils";

import { useOnboardingGuide } from "../onboarding/onboarding-guide-provider";

type SettingsSection =
  | "account"
  | "appearance"
  | "memory"
  | "connectors"
  | "models"
  | "tools"
  | "skills"
  | "notification"
  | "userManagement"
  | "inviteCodes"
  | "logViewer";

type SettingsDialogProps = React.ComponentProps<typeof Dialog> & {
  defaultSection?: SettingsSection;
};

// Radix renders open dialogs with role="dialog"/"alertdialog" and
// data-state="open". If nothing matches, no dialog still needs the body lock.
const OPEN_DIALOG_SELECTOR =
  '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]';

/**
 * Safety net for the global body lock Radix modal dialogs install
 * (`pointer-events: none`, `overflow: hidden`, `data-scroll-locked`).
 * Nested/overlapping dialogs can leave those behind on `document.body`,
 * which makes the whole page (including the sidebar) unclickable until a
 * refresh. Only resets when no dialog is genuinely open.
 */
function releaseStaleBodyScrollLock() {
  if (typeof document === "undefined") return;
  if (document.querySelector(OPEN_DIALOG_SELECTOR)) return;
  const { body } = document;
  if (body.style.pointerEvents === "none") {
    body.style.pointerEvents = "";
  }
  if (body.style.overflow === "hidden") {
    body.style.overflow = "";
  }
  if (body.hasAttribute("data-scroll-locked")) {
    body.removeAttribute("data-scroll-locked");
  }
}

/**
 * Re-checks the body lock after the settings dialog closes or the route
 * changes. The delay lets Radix finish its own layer cleanup first (it runs
 * on unmount, after the exit animation), then a second pass covers dialogs
 * that are still animating out on the first pass.
 */
function useReleaseStaleBodyScrollLock(open: boolean | undefined) {
  const pathname = usePathname();
  const wasOpenRef = useRef(false);

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open === true;
    if (!wasOpen || open) return;
    const timers = [250, 700].map((delay) =>
      window.setTimeout(releaseStaleBodyScrollLock, delay),
    );
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, [open]);

  useEffect(() => {
    const timers = [250, 700].map((delay) =>
      window.setTimeout(releaseStaleBodyScrollLock, delay),
    );
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, [pathname]);
}

export function SettingsDialog(props: SettingsDialogProps) {
  const { defaultSection = "appearance", ...dialogProps } = props;
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = isAdminUser(user);
  const { step } = useOnboardingGuide();
  const [activeSection, setActiveSection] =
    useState<SettingsSection>(defaultSection);
  const [connectorFormOpen, setConnectorFormOpen] = useState(false);
  const [modelFormOpen, setModelFormOpen] = useState(false);
  const settingsOpen = dialogProps.open;

  const slotStoreRef = useRef<ReturnType<
    typeof createSettingsDialogSlotStore
  > | null>(null);
  slotStoreRef.current ??= createSettingsDialogSlotStore();
  const slotStore = slotStoreRef.current;

  useReleaseStaleBodyScrollLock(dialogProps.open);

  const preventNestedDialogDismiss =
    connectorFormOpen || modelFormOpen
      ? (event: Event) => {
          event.preventDefault();
        }
      : undefined;

  useEffect(() => {
    // When opening the dialog, ensure the active section follows the caller's intent.
    // This allows triggers like "About" to open the dialog directly on that page.
    if (dialogProps.open) {
      setActiveSection(defaultSection);
    }
  }, [defaultSection, dialogProps.open]);

  useEffect(() => {
    if (activeSection !== "connectors") {
      setConnectorFormOpen(false);
    }
    if (activeSection !== "models") {
      setModelFormOpen(false);
    }
  }, [activeSection]);

  const sections = useMemo(
    () => {
      const base: { id: SettingsSection; label: string; icon: typeof UserIcon }[] = [
        {
          id: "account",
          label: t.settings.sections.account,
          icon: UserIcon,
        },
        {
          id: "appearance",
          label: t.settings.sections.appearance,
          icon: PaletteIcon,
        },
        {
          id: "notification",
          label: t.settings.sections.notification,
          icon: BellIcon,
        },
        {
          id: "memory",
          label: t.settings.sections.memory,
          icon: BrainIcon,
        },
        {
          id: "connectors",
          label: t.settings.sections.connectors,
          icon: DatabaseIcon,
        },
        {
          id: "models",
          label: t.settings.sections.models,
          icon: BotIcon,
        },
        { id: "tools", label: t.settings.sections.tools, icon: PlugIcon },
        { id: "skills", label: t.settings.sections.skills, icon: SparklesIcon },
      ];
      if (isAdmin) {
        base.push({
          id: "userManagement",
          label: t.settings.sections.userManagement,
          icon: UsersIcon,
        });
        base.push({
          id: "inviteCodes",
          label: t.settings.sections.inviteCodes,
          icon: TicketIcon,
        });
        base.push({
          id: "logViewer",
          label: t.settings.sections.logViewer,
          icon: ScrollTextIcon,
        });
      }
      return base;
    },
    [
      t.settings.sections.account,
      t.settings.sections.appearance,
      t.settings.sections.memory,
      t.settings.sections.connectors,
      t.settings.sections.models,
      t.settings.sections.tools,
      t.settings.sections.skills,
      t.settings.sections.notification,
      t.settings.sections.userManagement,
      t.settings.sections.inviteCodes,
      t.settings.sections.logViewer,
      isAdmin,
    ],
  );
  return (
    <SettingsDialogSlotProvider store={slotStore}>
      <Dialog
        {...dialogProps}
        onOpenChange={(open) => props.onOpenChange?.(open)}
      >
      <DialogContent
        className="flex h-[75vh] max-h-[calc(100vh-2rem)] flex-col sm:max-w-5xl md:max-w-6xl"
        aria-describedby={undefined}
        onInteractOutside={preventNestedDialogDismiss}
        onPointerDownOutside={preventNestedDialogDismiss}
        onFocusOutside={preventNestedDialogDismiss}
      >
        <DialogHeader className="gap-1">
          <DialogTitle>{t.settings.title}</DialogTitle>
          <p className="text-muted-foreground text-sm">
            {t.settings.description}
          </p>
        </DialogHeader>
        <div className="grid min-h-0 flex-1 gap-4 md:grid-cols-[220px_minmax(0,1fr)]">
          <nav className="bg-sidebar min-h-0 overflow-y-auto rounded-lg border p-2">
            <ul className="space-y-1 pr-1">
              {sections.map(({ id, label, icon: Icon }) => {
                const active = activeSection === id;
                return (
                  <li key={id}>
                    <button
                      type="button"
                      id={id === "models" ? "onboarding-models-tab" : undefined}
                      onClick={() => {
                        setActiveSection(id);
                        if (id === "models" && step === 2) {
                          window.dispatchEvent(new Event("onboarding:advance"));
                        }
                      }}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                        active
                          ? "bg-primary text-primary-foreground shadow-sm"
                          : "text-muted-foreground hover:bg-muted hover:text-foreground",
                      )}
                    >
                      <Icon className="size-4" />
                      <span>{label}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>
          {activeSection === "logViewer" && isAdmin ? (
            <div className="flex h-full min-h-0 flex-col rounded-lg border p-6">
              <LogViewerSettingsPage />
            </div>
          ) : (
            <ScrollArea className="h-full min-h-0 rounded-lg border">
              <div className="space-y-8 p-6">
                {activeSection === "account" && <AccountSettingsPage />}
                {activeSection === "appearance" && <AppearanceSettingsPage />}
                {activeSection === "memory" && <MemorySettingsPage />}
                {activeSection === "connectors" && (
                  <ConnectorSettingsPage
                    settingsOpen={settingsOpen}
                    onFormOpenChange={setConnectorFormOpen}
                  />
                )}
                {activeSection === "models" && (
                  <ModelSettingsPage
                    settingsOpen={settingsOpen}
                    onFormOpenChange={setModelFormOpen}
                  />
                )}
                {activeSection === "tools" && <ToolSettingsPage />}
                {activeSection === "skills" && (
                  <SkillSettingsPage
                    onClose={() => props.onOpenChange?.(false)}
                  />
                )}
                {activeSection === "notification" && (
                  <NotificationSettingsPage />
                )}
                {activeSection === "userManagement" && isAdmin && (
                  <UserManagementSettingsPage />
                )}
                {activeSection === "inviteCodes" && isAdmin && (
                  <InviteCodeSettingsPage />
                )}
              </div>
            </ScrollArea>
          )}
        </div>
      </DialogContent>
      </Dialog>
      <SettingsDialogSlotHost slot="model" />
    </SettingsDialogSlotProvider>
  );
}
