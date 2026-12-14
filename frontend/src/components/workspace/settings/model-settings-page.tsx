"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  BotIcon,
  KeyRoundIcon,
  Loader2Icon,
  PencilIcon,
  PlusIcon,
  Trash2Icon,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useI18n } from "@/core/i18n/hooks";
import {
  buildApiKeyUpdateValue,
  createCustomModel,
  deleteCustomModel,
  loadCustomModels,
  MASKED_API_KEY,
  updateCustomModel,
  type CustomModel,
  type ModelProvider,
  type ThinkingProtocol,
} from "@/core/models/config-api";
import { useLocalSettings } from "@/core/settings";
import { cn } from "@/lib/utils";

import { useOnboardingGuide } from "../onboarding/onboarding-guide-provider";

import {
  getThinkingHint,
  getThinkingToggleState,
} from "./model-capabilities";
import { SettingsDialogSlot } from "./settings-dialog-slots";
import { SettingsSection } from "./settings-section";

type ModelForm = {
  id: string | null;
  name: string;
  provider: ModelProvider;
  model: string;
  baseUrl: string;
  apiKey: string;
  hasStoredKey: boolean;
  enabled: boolean;
  supportsThinking: boolean;
  supportsReasoningEffort: boolean;
  thinkingProtocol: ThinkingProtocol;
};

const GAIA_DEFAULTS = {
  name: "yumcode-pro",
  model: "yumcode-pro",
  baseUrl: "http://api.llm.prd.yumc.local/v1",
} as const;

const DEFAULT_BASE_URLS: Record<ModelProvider, string> = {
  gaia: GAIA_DEFAULTS.baseUrl,
  openai: "https://api.openai.com/v1",
  anthropic: "https://api.anthropic.com",
};

const emptyForm: ModelForm = {
  id: null,
  name: GAIA_DEFAULTS.name,
  provider: "gaia",
  model: GAIA_DEFAULTS.model,
  baseUrl: GAIA_DEFAULTS.baseUrl,
  apiKey: "",
  hasStoredKey: false,
  enabled: true,
  supportsThinking: true,
  // Gaia models created via onboarding use thinking_protocol="none", so pro /
  // thinking / ultra mode would send reasoning_effort without any thinking
  // parameter. YUMC-style gateways reject that with HTTP 400.
  supportsReasoningEffort: false,
  thinkingProtocol: "none",
};

type ModelSettingsPageProps = {
  settingsOpen?: boolean;
  onFormOpenChange?: (open: boolean) => void;
};

function formFromModel(model: CustomModel): ModelForm {
  return {
    id: model.id,
    name: model.name,
    provider: model.provider,
    model: model.model,
    baseUrl: model.base_url ?? DEFAULT_BASE_URLS[model.provider],
    apiKey: model.has_api_key ? MASKED_API_KEY : "",
    hasStoredKey: model.has_api_key,
    enabled: model.enabled,
    supportsThinking: model.supports_thinking ?? true,
    supportsReasoningEffort: model.supports_reasoning_effort ?? true,
    thinkingProtocol: model.thinking_protocol ?? "none",
  };
}

type ReasoningEffortOverride = "minimal" | "low" | "medium" | "high";

const REASONING_EFFORT_AUTO = "auto";

export function ModelSettingsPage({
  settingsOpen = true,
  onFormOpenChange,
}: ModelSettingsPageProps) {
  const { t } = useI18n();
  const { step, exitGuide, clearOnboarding, markOnboardingNeeded } = useOnboardingGuide();
  const queryClient = useQueryClient();
  const [localSettings, setLocalSettings] = useLocalSettings();
  const [models, setModels] = useState<CustomModel[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [form, setForm] = useState<ModelForm>(emptyForm);
  const [formWarnings, setFormWarnings] = useState<string[]>([]);
  // The vLLM template toggles thinking through chat_template_kwargs, so a
  // reasoning-effort setting has no effect for that protocol.
  const isQwenProtocol = form.thinkingProtocol === "qwen";
  const thinkingToggleState = getThinkingToggleState(
    form.provider,
    form.thinkingProtocol,
  );
  const thinkingHint = getThinkingHint(form.provider, form.thinkingProtocol);

  const refreshModels = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await loadCustomModels();
      setModels(rows);
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : t.settings.models.loadFailed,
      );
    } finally {
      setLoading(false);
    }
  }, [t.settings.models.loadFailed]);

  useEffect(() => {
    if (settingsOpen) {
      void refreshModels();
    }
  }, [refreshModels, settingsOpen]);

  useEffect(() => {
    onFormOpenChange?.(dialogOpen);
  }, [dialogOpen, onFormOpenChange]);

  const openCreateDialog = () => {
    setForm(emptyForm);
    setFormWarnings([]);
    setDialogOpen(true);
    if (step === 3) {
      window.dispatchEvent(new Event("onboarding:advance"));
    }
  };

  const openEditDialog = (model: CustomModel) => {
    setForm(formFromModel(model));
    setFormWarnings([]);
    setDialogOpen(true);
  };

  const invalidateModelLists = async () => {
    await queryClient.invalidateQueries({ queryKey: ["models"] });
    await refreshModels();
  };

  const handleSave = async () => {
    const name = form.name.trim();
    const modelId = form.model.trim();
    if (!name || !modelId) {
      toast.error(t.settings.models.validationRequired);
      return;
    }

    setSaving(true);
    try {
      const wasCreating = !form.id;
      let saved: CustomModel;
      if (form.id) {
        const apiKey = buildApiKeyUpdateValue(form.apiKey, form.hasStoredKey);
        saved = await updateCustomModel(form.id, {
          name,
          provider: form.provider,
          model: modelId,
          base_url: form.baseUrl.trim() || null,
          enabled: form.enabled,
          supports_thinking: form.supportsThinking,
          supports_reasoning_effort: form.supportsReasoningEffort,
          thinking_protocol: form.thinkingProtocol,
          ...(apiKey !== undefined ? { api_key: apiKey } : {}),
        });
      } else {
        saved = await createCustomModel({
          name,
          provider: form.provider,
          model: modelId,
          base_url: form.baseUrl.trim() || null,
          api_key: form.apiKey.trim() || null,
          enabled: form.enabled,
          supports_thinking: form.supportsThinking,
          supports_reasoning_effort: form.supportsReasoningEffort,
          thinking_protocol: form.thinkingProtocol,
        });
      }

      const warnings = saved.capability_warnings ?? [];
      if (warnings.length > 0) {
        // Keep the dialog open so the user can adjust the protocol without
        // losing the saved capability choice.
        setFormWarnings(warnings);
        setForm((current) => ({
          ...current,
          id: saved.id,
          hasStoredKey: saved.has_api_key,
          apiKey: saved.has_api_key ? MASKED_API_KEY : current.apiKey,
        }));
        toast.warning(warnings.join("；"));
      } else {
        setFormWarnings([]);
        toast.success(
          wasCreating
            ? t.settings.models.createSuccess
            : t.settings.models.updateSuccess,
        );
        setDialogOpen(false);
      }

      // Sync onboarding state based on provider changes
      if (!wasCreating) {
        // Editing existing model — check if provider changed
        const original = models.find((m) => m.id === form.id);
        const oldProvider = original?.provider;
        const newProvider = form.provider;
        if (oldProvider === "gaia" && newProvider !== "gaia") {
          // Gaia → non-Gaia: re-check if any Gaia remain
          const remaining = await loadCustomModels();
          if (!remaining.some((m) => m.provider === "gaia")) {
            markOnboardingNeeded();
          }
        } else if (oldProvider !== "gaia" && newProvider === "gaia") {
          // Non-Gaia → Gaia: clear onboarding
          clearOnboarding();
        }
      } else if (form.provider === "gaia") {
        // New Gaia model created
        clearOnboarding();
      }
      await invalidateModelLists();
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : t.settings.models.saveFailed,
      );
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (model: CustomModel) => {
    if (
      !window.confirm(
        t.settings.models.deleteConfirm.replace("{name}", model.name),
      )
    ) {
      return;
    }
    try {
      await deleteCustomModel(model.id);
      toast.success(t.settings.models.deleteSuccess);
      await invalidateModelLists();
      // If the deleted model was Gaia, check if any Gaia models remain
      if (model.provider === "gaia") {
        const remaining = await loadCustomModels();
        const hasGaiaLeft = remaining.some((m) => m.provider === "gaia");
        if (!hasGaiaLeft) {
          markOnboardingNeeded();
        }
      }
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : t.settings.models.deleteFailed,
      );
    }
  };

  const handleProviderChange = (provider: ModelProvider) => {
    setForm((current) => {
      if (provider === "gaia") {
        return {
          ...current,
          provider,
          name: GAIA_DEFAULTS.name,
          model: GAIA_DEFAULTS.model,
          baseUrl: GAIA_DEFAULTS.baseUrl,
          // See emptyForm: reasoning effort + thinking_protocol="none" is
          // rejected by YUMC-style gateways with 400.
          supportsReasoningEffort: false,
        };
      }
      return {
        ...current,
        provider,
        name: "",
        model: "",
        baseUrl: DEFAULT_BASE_URLS[provider],
        supportsReasoningEffort: true,
      };
    });
  };

  return (
    <SettingsSection
      title={t.settings.models.title}
      description={t.settings.models.description}
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-muted-foreground text-sm">
          {t.settings.models.hint}
        </p>
        <Button
          id="onboarding-add-model-button"
          type="button"
          size="sm"
          onClick={openCreateDialog}
        >
          <PlusIcon className="size-4" />
          {t.settings.models.addModel}
        </Button>
      </div>

      <div className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2">
        <div>
          <p className="text-sm font-medium">
            {t.settings.models.reasoningEffortOverride}
          </p>
          <p className="text-muted-foreground text-xs">
            {t.settings.models.reasoningEffortOverrideDescription}
          </p>
        </div>
        <Select
          value={
            localSettings.context.reasoning_effort ?? REASONING_EFFORT_AUTO
          }
          onValueChange={(value) =>
            setLocalSettings("context", {
              reasoning_effort:
                value === REASONING_EFFORT_AUTO
                  ? undefined
                  : (value as ReasoningEffortOverride),
            })
          }
        >
          <SelectTrigger className="w-40">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={REASONING_EFFORT_AUTO}>
              {t.settings.models.reasoningEffortAuto}
            </SelectItem>
            <SelectItem value="minimal">
              {t.inputBox.reasoningEffortMinimal}
            </SelectItem>
            <SelectItem value="low">{t.inputBox.reasoningEffortLow}</SelectItem>
            <SelectItem value="medium">
              {t.inputBox.reasoningEffortMedium}
            </SelectItem>
            <SelectItem value="high">
              {t.inputBox.reasoningEffortHigh}
            </SelectItem>
          </SelectContent>
        </Select>
      </div>

      {loading ? (
        <div className="text-muted-foreground flex items-center gap-2 py-8 text-sm">
          <Loader2Icon className="size-4 animate-spin" />
          {t.common.loading}
        </div>
      ) : models.length === 0 ? (
        <Card>
          <CardContent className="text-muted-foreground py-10 text-center text-sm">
            {t.settings.models.empty}
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {models.map((model) => (
            <Card key={model.id}>
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1">
                    <CardTitle className="flex items-center gap-2 text-base">
                      <BotIcon className="size-4" />
                      {model.name}
                    </CardTitle>
                    <CardDescription>{model.model}</CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={model.enabled ? "default" : "secondary"}>
                      {model.enabled
                        ? t.settings.models.enabled
                        : t.settings.models.disabled}
                    </Badge>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => openEditDialog(model)}
                    >
                      <PencilIcon className="size-4" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => void handleDelete(model)}
                    >
                      <Trash2Icon className="size-4" />
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="grid gap-2 text-sm md:grid-cols-2">
                <div>
                  <span className="text-muted-foreground">
                    {t.settings.models.provider}:
                  </span>{" "}
                  {model.provider}
                </div>
                <div>
                  <span className="text-muted-foreground">
                    {t.settings.models.baseUrl}:
                  </span>{" "}
                  {model.base_url ?? "—"}
                </div>
                <div>
                  <span className="text-muted-foreground">
                    {t.settings.models.apiKey}:
                  </span>{" "}
                  {model.has_api_key
                    ? t.settings.models.apiKeySet.replace(
                        "{lastFour}",
                        model.api_key_last_four ?? "****",
                      )
                    : t.settings.models.apiKeyMissing}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <SettingsDialogSlot slot="model">
        <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        {/* During onboarding, the guide UI (spotlight card, image lightbox)
            renders in a body-level portal outside this dialog's DOM. Clicks
            on it would be treated as "outside" by Radix DismissableLayer and
            close the dialog — block that while the guide is active. */}
        <DialogContent
          className="sm:max-w-2xl max-h-[85vh] grid-rows-[auto_minmax(0,1fr)_auto]"
          onPointerDownOutside={
            step != null ? (e) => e.preventDefault() : undefined
          }
          onInteractOutside={
            step != null ? (e) => e.preventDefault() : undefined
          }
        >
          <DialogHeader>
            <DialogTitle>
              {form.id
                ? t.settings.models.editModel
                : t.settings.models.addModel}
            </DialogTitle>
            <DialogDescription>
              {t.settings.models.formDescription}
            </DialogDescription>
          </DialogHeader>

          {/* The guide spotlight covers this wrapper (fields + footer), so the
              save button stays clickable during onboarding step 4. */}
          <div
            id="onboarding-add-model-form"
            className="grid min-h-0 grid-rows-[minmax(0,1fr)_auto] gap-4"
          >
          <div className="grid min-h-0 gap-4 overflow-y-auto pr-1">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              <span>{t.settings.models.provider}</span>
              <Select
                value={form.provider}
                onValueChange={handleProviderChange}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="gaia">Gaia</SelectItem>
                  <SelectItem value="openai">OpenAI</SelectItem>
                  <SelectItem value="anthropic">Anthropic</SelectItem>
                </SelectContent>
              </Select>
            </label>
          </div>

          <div className="grid gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              <span>{t.settings.models.name}</span>
              <Input
                value={form.name}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    name: event.target.value,
                  }))
                }
                placeholder={t.settings.models.namePlaceholder}
              />
            </label>

            <label className="grid gap-2 text-sm">
              <span>{t.settings.models.modelId}</span>
              <Input
                value={form.model}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    model: event.target.value,
                  }))
                }
                placeholder={t.settings.models.modelIdPlaceholder}
              />
            </label>

            <label className="grid gap-2 text-sm">
              <span>{t.settings.models.baseUrl}</span>
              <Input
                value={form.baseUrl}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    baseUrl: event.target.value,
                  }))
                }
                placeholder={DEFAULT_BASE_URLS[form.provider]}
              />
            </label>

            <label className="grid gap-2 text-sm">
              <span className="flex items-center gap-2">
                <KeyRoundIcon className="size-4" />
                {t.settings.models.apiKey}
              </span>
              <Input
                type="password"
                value={form.apiKey}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    apiKey: event.target.value,
                  }))
                }
                placeholder={
                  form.hasStoredKey
                    ? t.settings.models.apiKeyKeepExisting
                    : t.settings.models.apiKeyPlaceholder
                }
              />
            </label>

            <div className="flex items-center justify-between rounded-lg border px-3 py-2">
              <div>
                <p className="text-sm font-medium">
                  {t.settings.models.supportsThinking}
                </p>
                <p className="text-muted-foreground text-xs">
                  {t.settings.models.supportsThinkingDescription}
                </p>
                {thinkingHint === "protocol" && (
                  <p className="mt-1 text-xs text-amber-600">
                    {t.settings.models.thinkingProtocolMissingHint}
                  </p>
                )}
                {thinkingHint === "provider" && (
                  <p className="mt-1 text-xs text-amber-600">
                    {t.settings.models.thinkingProviderUnsupportedHint}
                  </p>
                )}
              </div>
              <Switch
                checked={form.supportsThinking}
                disabled={thinkingToggleState.disabled}
                className={cn(
                  !thinkingToggleState.canSendParams &&
                    "ring-1 ring-amber-500/40",
                )}
                onCheckedChange={(supportsThinking) =>
                  setForm((current) => ({ ...current, supportsThinking }))
                }
              />
            </div>

            <div
              className={cn(
                "flex items-center justify-between rounded-lg border px-3 py-2",
                isQwenProtocol && "opacity-60",
              )}
            >
              <div>
                <p className="text-sm font-medium">
                  {t.settings.models.supportsReasoningEffort}
                </p>
                <p className="text-muted-foreground text-xs">
                  {t.settings.models.supportsReasoningEffortDescription}
                </p>
                {isQwenProtocol && (
                  <p className="text-muted-foreground mt-1 text-xs">
                    {t.settings.models.reasoningEffortQwenDisabled}
                  </p>
                )}
              </div>
              <Switch
                checked={form.supportsReasoningEffort}
                disabled={isQwenProtocol}
                onCheckedChange={(supportsReasoningEffort) =>
                  setForm((current) => ({
                    ...current,
                    supportsReasoningEffort,
                  }))
                }
              />
            </div>

            <div className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2 sm:col-span-2">
              <div>
                <p className="text-sm font-medium">
                  {t.settings.models.thinkingProtocol}
                </p>
                <p className="text-muted-foreground text-xs">
                  {t.settings.models.thinkingProtocolDescription}
                </p>
              </div>
              <Select
                value={form.thinkingProtocol}
                onValueChange={(value) =>
                  setForm((current) => ({
                    ...current,
                    thinkingProtocol: value as ThinkingProtocol,
                  }))
                }
              >
                <SelectTrigger className="w-44 shrink-0">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">
                    {t.settings.models.thinkingProtocolNone}
                  </SelectItem>
                  <SelectItem value="qwen">
                    {t.settings.models.thinkingProtocolQwen}
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center justify-between rounded-lg border px-3 py-2 sm:col-span-2">
              <div>
                <p className="text-sm font-medium">
                  {t.settings.models.enabled}
                </p>
                <p className="text-muted-foreground text-xs">
                  {t.settings.models.enabledDescription}
                </p>
              </div>
              <Switch
                checked={form.enabled}
                onCheckedChange={(enabled) =>
                  setForm((current) => ({ ...current, enabled }))
                }
              />
            </div>
          </div>
          </div>
          </div>

          {formWarnings.length > 0 && (
            <div className="space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-700">
              {formWarnings.map((warning) => (
                <p key={warning}>{warning}</p>
              ))}
            </div>
          )}

          <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setFormWarnings([]);
                  setDialogOpen(false);
                  // If the guide is active, canceling means the user is
                  // abandoning model setup — exit the guide too so it does
                  // not point at a dialog that is no longer open.
                  if (step != null) {
                    exitGuide();
                  }
                }}
                disabled={saving}
              >
                {t.common.cancel}
              </Button>
              <Button
                type="button"
                onClick={() => void handleSave()}
                disabled={saving}
                className={cn(saving && "pointer-events-none")}
              >
                {saving ? (
                  <>
                    <Loader2Icon className="size-4 animate-spin" />
                    {t.common.loading}
                  </>
                ) : (
                  t.common.save
                )}
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
        </Dialog>
      </SettingsDialogSlot>
    </SettingsSection>
  );
}
