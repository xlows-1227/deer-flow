"use client";

import {
  CheckCheckIcon,
  CheckIcon,
  DatabaseIcon,
  ShieldAlertIcon,
} from "lucide-react";
import { useMemo, useState } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import type {
  ConnectorCapabilityDefinition,
  ConnectorInstance,
  ConnectorTypeDefinition,
} from "@/core/connectors/types";
import { useI18n } from "@/core/i18n/hooks";
import {
  useAgentReleases,
  type AgentConnectorGrant,
} from "@/core/published-agents";
import { cn } from "@/lib/utils";

interface ConnectorGrantsProps {
  agentId: string;
  currentReleaseId: string | null;
  /** 已保存草稿的授权，用于比对线上 Release。 */
  savedGrants: AgentConnectorGrant[];
  connectors: ConnectorInstance[];
  connectorTypes: ConnectorTypeDefinition[];
  grants: AgentConnectorGrant[];
  isLoading?: boolean;
  loadError?: unknown;
  onChange: (grants: AgentConnectorGrant[]) => void;
}

export interface CapabilityView {
  id: string;
  label: string;
  description: string | null;
  groupKey: string;
  highRisk: boolean;
  risk: "low" | "medium" | "high";
  /** 后端是否缺少能力元数据，需要降级展示。 */
  metadataMissing: boolean;
}

export interface CapabilityGroup {
  key: string;
  items: CapabilityView[];
}

export type GrantPreset = "read" | "schema" | "full";

/**
 * 预设按后端 category 组合而成（能力标识不在此处硬编码）：
 * 只读查询 = 发现 + 查询；结构分析 = 再叠加结构；全读 = 所有非高危能力。
 */
const PRESET_CATEGORIES: Record<Exclude<GrantPreset, "full">, string[]> = {
  read: ["list", "query"],
  schema: ["list", "query", "schema"],
};

function grantKey(connectorId: string, capability: string) {
  return `${connectorId}:${capability}`;
}

function namespaceOf(capabilityId: string) {
  const index = capabilityId.indexOf(".");
  return index > 0 ? capabilityId.slice(0, index) : capabilityId;
}

/** 后端文案按 locale 返回；缺失时回落到中文、英文，再回落到第一个可用值。 */
function localizedText(
  value: ConnectorCapabilityDefinition["display_name"] | undefined,
  locale: string,
): string {
  if (!value) {
    return "";
  }
  return (
    value[locale] ??
    value["zh-CN"] ??
    value["en-US"] ??
    Object.values(value)[0] ??
    ""
  );
}

/**
 * 优先使用接口返回的能力元数据；只有 capabilities 字符串时按命名空间降级分组，
 * 且全部视为非高危、无说明。
 */
export function normalizeCapabilities(
  definitions: ConnectorCapabilityDefinition[] | undefined,
  capabilities: string[] = [],
  locale = "zh-CN",
): CapabilityView[] {
  const seen = new Set<string>();

  if (definitions && definitions.length > 0) {
    return definitions.flatMap((definition) => {
      if (!definition.name || seen.has(definition.name)) {
        return [];
      }
      seen.add(definition.name);
      const label = localizedText(definition.display_name, locale);
      const description = localizedText(definition.description, locale);
      return [
        {
          id: definition.name,
          label: label || definition.name,
          description: description || null,
          groupKey: definition.category || namespaceOf(definition.name),
          highRisk: definition.risk === "high",
          risk: definition.risk,
          metadataMissing: false,
        },
      ];
    });
  }

  return capabilities.flatMap((capability) => {
    if (!capability || seen.has(capability)) {
      return [];
    }
    seen.add(capability);
    return [
      {
        id: capability,
        label: capability,
        description: null,
        groupKey: namespaceOf(capability),
        highRisk: false,
        risk: "low" as const,
        metadataMissing: true,
      },
    ];
  });
}

export function groupCapabilities(items: CapabilityView[]): {
  groups: CapabilityGroup[];
  highRisk: CapabilityGroup[];
} {
  const standard = new Map<string, CapabilityGroup>();
  const risky = new Map<string, CapabilityGroup>();

  for (const item of items) {
    const bucket = item.highRisk ? risky : standard;
    const existing = bucket.get(item.groupKey);
    if (existing) {
      existing.items.push(item);
      continue;
    }
    bucket.set(item.groupKey, { key: item.groupKey, items: [item] });
  }

  return { groups: [...standard.values()], highRisk: [...risky.values()] };
}

export function presetIds(
  items: CapabilityView[],
  preset: GrantPreset,
): string[] {
  const safe = items.filter((item) => !item.highRisk);
  if (preset === "full") {
    return safe.map((item) => item.id);
  }
  const categories = new Set(PRESET_CATEGORIES[preset]);
  return safe
    .filter((item) => categories.has(item.groupKey))
    .map((item) => item.id);
}

export function matchPreset(
  items: CapabilityView[],
  granted: Set<string>,
): GrantPreset | "custom" {
  const grantedKey = [...granted].sort().join("|");
  for (const preset of ["full", "read", "schema"] as const) {
    const ids = presetIds(items, preset).sort();
    if (ids.length > 0 && ids.join("|") === grantedKey) {
      return preset;
    }
  }
  return "custom";
}

/**
 * 高危能力被批量操作（预设、全选）撤销时需要二次确认：
 * 返回已授予、且不在下一份授权清单里的高危能力。
 */
export function highRiskRevocations(
  items: CapabilityView[],
  granted: string[],
  next: string[],
): string[] {
  const highRisk = new Set(
    items.filter((item) => item.highRisk).map((item) => item.id),
  );
  const nextIds = new Set(next);
  return granted.filter((id) => highRisk.has(id) && !nextIds.has(id));
}

function GrantCheckbox({ checked }: { checked: boolean }) {
  return (
    <span
      className={cn(
        "flex size-4 shrink-0 items-center justify-center rounded border",
        checked && "border-foreground bg-foreground text-background",
      )}
    >
      {checked ? <CheckIcon className="size-3" /> : null}
    </span>
  );
}

export function ConnectorGrants({
  agentId,
  currentReleaseId,
  savedGrants,
  connectors,
  connectorTypes,
  grants,
  isLoading = false,
  loadError,
  onChange,
}: ConnectorGrantsProps) {
  const { t, locale } = useI18n();
  const { releases } = useAgentReleases(agentId);
  const [view, setView] = useState<"connector" | "capability">("connector");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<
    | { kind: "grant"; connectorId: string; capabilityId: string }
    | {
        kind: "revoke";
        connectorId: string;
        capabilityIds: string[];
        nextCapabilityIds: string[];
      }
    | null
  >(null);

  const capabilityMap = useMemo(() => {
    const map = new Map<string, CapabilityView[]>();
    for (const connector of connectors) {
      const type = connectorTypes.find(
        (candidate) => candidate.type === connector.type,
      );
      map.set(
        connector.id,
        normalizeCapabilities(
          type?.capability_definitions,
          type?.capabilities ?? [],
          locale,
        ),
      );
    }
    return map;
  }, [connectors, connectorTypes, locale]);

  const grantedKeys = useMemo(
    () =>
      new Set(
        grants.map((grant) =>
          grantKey(grant.connector_instance_id, grant.capability),
        ),
      ),
    [grants],
  );

  const currentRelease = useMemo(
    () => releases.find((release) => release.id === currentReleaseId) ?? null,
    [currentReleaseId, releases],
  );

  const unpublishedDiff = useMemo(() => {
    if (!currentRelease) {
      return null;
    }
    const saved = new Set(
      savedGrants.map((grant) =>
        grantKey(grant.connector_instance_id, grant.capability),
      ),
    );
    const live = new Set(
      currentRelease.connector_grants.map((grant) =>
        grantKey(grant.connector_instance_id, grant.capability),
      ),
    );
    const added = [...saved].filter((key) => !live.has(key));
    const removed = [...live].filter((key) => !saved.has(key));
    return added.length > 0 || removed.length > 0 ? { added, removed } : null;
  }, [currentRelease, savedGrants]);

  const activeConnector =
    connectors.find((connector) => connector.id === selectedId) ??
    connectors[0] ??
    null;

  function isEditable(connector: ConnectorInstance) {
    return connector.status === "active";
  }

  function applyConnector(connectorId: string, capabilityIds: string[]) {
    const next = grants.filter(
      (grant) => grant.connector_instance_id !== connectorId,
    );
    for (const capability of new Set(capabilityIds)) {
      next.push({ connector_instance_id: connectorId, capability });
    }
    next.sort(
      (left, right) =>
        left.connector_instance_id.localeCompare(right.connector_instance_id) ||
        left.capability.localeCompare(right.capability),
    );
    onChange(next);
  }

  function grantedOf(connectorId: string) {
    return grants
      .filter((grant) => grant.connector_instance_id === connectorId)
      .map((grant) => grant.capability);
  }

  function setCapability(
    connectorId: string,
    capabilityId: string,
    nextGranted: boolean,
  ) {
    const current = grantedOf(connectorId);
    applyConnector(
      connectorId,
      nextGranted
        ? [...current, capabilityId]
        : current.filter((capability) => capability !== capabilityId),
    );
  }

  function requestToggle(
    connectorId: string,
    capability: CapabilityView,
    nextGranted: boolean,
  ) {
    if (nextGranted && capability.highRisk) {
      setPendingAction({
        kind: "grant",
        connectorId,
        capabilityId: capability.id,
      });
      return;
    }
    setCapability(connectorId, capability.id, nextGranted);
  }

  function toggleGroup(connector: ConnectorInstance, group: CapabilityGroup) {
    const current = new Set(grantedOf(connector.id));
    const editableItems = group.items.filter((item) => !item.highRisk);
    const allGranted =
      editableItems.length > 0 &&
      editableItems.every((item) => current.has(item.id));
    for (const item of editableItems) {
      if (allGranted) {
        current.delete(item.id);
      } else {
        current.add(item.id);
      }
    }
    applyConnector(connector.id, [...current]);
  }

  /**
   * 批量改写某个 Connector 的授权清单。若这一步会撤销已授予的高危能力，
   * 先要求二次确认，避免预设/全选在无感知的情况下收回高危授权。
   */
  function requestGrantList(
    connectorId: string,
    items: CapabilityView[],
    nextCapabilityIds: string[],
  ) {
    const revoked = highRiskRevocations(items, grantedOf(connectorId), nextCapabilityIds);
    if (revoked.length > 0) {
      setPendingAction({
        kind: "revoke",
        connectorId,
        capabilityIds: revoked,
        nextCapabilityIds,
      });
      return;
    }
    applyConnector(connectorId, nextCapabilityIds);
  }

  function applyPreset(connector: ConnectorInstance, preset: GrantPreset) {
    const items = capabilityMap.get(connector.id) ?? [];
    requestGrantList(connector.id, items, presetIds(items, preset));
  }

  function selectAllForConnector(connectorId: string) {
    const items = capabilityMap.get(connectorId) ?? [];
    requestGrantList(
      connectorId,
      items,
      items.filter((item) => !item.highRisk).map((item) => item.id),
    );
  }

  const matrixRows = useMemo(() => {
    const rows = new Map<string, CapabilityView>();
    for (const connector of connectors) {
      for (const item of capabilityMap.get(connector.id) ?? []) {
        const existing = rows.get(item.id);
        if (!existing || (existing.metadataMissing && !item.metadataMissing)) {
          rows.set(item.id, item);
        }
      }
    }
    return [...rows.values()];
  }, [capabilityMap, connectors]);

  function toggleRow(capability: CapabilityView) {
    const targets = connectors.filter(
      (connector) =>
        isEditable(connector) &&
        (capabilityMap.get(connector.id) ?? []).some(
          (item) => item.id === capability.id,
        ),
    );
    if (targets.length === 0) {
      return;
    }
    const allGranted = targets.every((connector) =>
      grantedKeys.has(grantKey(connector.id, capability.id)),
    );
    let next = grants;
    for (const connector of targets) {
      const current = new Set(
        next
          .filter((grant) => grant.connector_instance_id === connector.id)
          .map((grant) => grant.capability),
      );
      if (allGranted) {
        current.delete(capability.id);
      } else {
        current.add(capability.id);
      }
      next = [
        ...next.filter((grant) => grant.connector_instance_id !== connector.id),
        ...[...current].map((capabilityId) => ({
          connector_instance_id: connector.id,
          capability: capabilityId,
        })),
      ];
    }
    next.sort(
      (left, right) =>
        left.connector_instance_id.localeCompare(right.connector_instance_id) ||
        left.capability.localeCompare(right.capability),
    );
    onChange(next);
  }

  function summaryOf(connectorId: string) {
    const items = capabilityMap.get(connectorId) ?? [];
    const grantedItems = items.filter((item) =>
      grantedKeys.has(grantKey(connectorId, item.id)),
    );
    return {
      total: items.length,
      granted: grantedItems.length,
      highRisk: grantedItems.filter((item) => item.highRisk).length,
      metadataMissing: items.some((item) => item.metadataMissing),
    };
  }

  function categoryLabel(key: string) {
    return t.publishedAgents.studio.grantsGroupLabel(key, key);
  }

  if (isLoading) {
    return (
      <div className="grid gap-4 lg:grid-cols-[248px_minmax(0,1fr)]">
        <Skeleton className="h-56 rounded-xl" />
        <Skeleton className="h-96 rounded-xl" />
      </div>
    );
  }

  if (loadError) {
    const loadErrorMessage =
      loadError instanceof Error
        ? loadError.message
        : typeof loadError === "string"
          ? loadError
          : null;
    return (
      <Alert variant="destructive">
        <ShieldAlertIcon />
        <AlertTitle>{t.publishedAgents.studio.grantsLoadError}</AlertTitle>
        {loadErrorMessage ? (
          <AlertDescription>{loadErrorMessage}</AlertDescription>
        ) : null}
      </Alert>
    );
  }

  if (connectors.length === 0) {
    return (
      <div className="text-muted-foreground bg-muted/15 flex min-h-52 flex-col items-center justify-center rounded-xl border border-dashed px-6 text-center text-sm">
        <DatabaseIcon className="mb-3 size-6" />
        {t.publishedAgents.studio.emptyConnectors}
      </div>
    );
  }

  const pendingCapability =
    pendingAction?.kind === "grant"
      ? (capabilityMap
          .get(pendingAction.connectorId)
          ?.find((item) => item.id === pendingAction.capabilityId) ?? null)
      : null;
  const pendingConnector = pendingAction
    ? connectors.find(
        (connector) => connector.id === pendingAction.connectorId,
      )
    : null;
  const pendingConnectorLabel =
    pendingConnector?.display_name ??
    pendingConnector?.name ??
    pendingAction?.connectorId ??
    "";

  function renderCapabilityRow(
    connector: ConnectorInstance,
    capability: CapabilityView,
  ) {
    const checked = grantedKeys.has(grantKey(connector.id, capability.id));
    const editable = isEditable(connector);
    return (
      <button
        key={capability.id}
        type="button"
        role="checkbox"
        aria-checked={checked}
        aria-label={`${connector.display_name ?? connector.name} ${capability.label}`}
        disabled={!editable}
        onClick={() => requestToggle(connector.id, capability, !checked)}
        className={cn(
          "hover:border-foreground/30 focus-visible:ring-ring/50 flex w-full items-start justify-between gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors outline-none focus-visible:ring-3 disabled:cursor-not-allowed",
          checked && "border-foreground/35 bg-foreground/[0.04]",
        )}
      >
        <span className="min-w-0">
          <span className="flex flex-wrap items-center gap-2">
            <span className="truncate text-xs font-medium">
              {capability.label}
            </span>
            {capability.highRisk ? (
              <Badge
                variant="outline"
                className="border-amber-300 text-[10px] text-amber-700 dark:border-amber-900 dark:text-amber-300"
              >
                {t.publishedAgents.studio.grantsHighRiskBadge}
              </Badge>
            ) : capability.risk === "medium" ? (
              <Badge
                variant="outline"
                className="text-muted-foreground text-[10px]"
              >
                {t.publishedAgents.studio.grantsMediumRiskBadge}
              </Badge>
            ) : null}
          </span>
          <span className="text-muted-foreground mt-1 block text-xs leading-5">
            {capability.description ?? capability.id}
          </span>
          {capability.description ? (
            <span className="text-muted-foreground/70 mt-0.5 block truncate font-mono text-[10px]">
              {capability.id}
            </span>
          ) : null}
        </span>
        <GrantCheckbox checked={checked} />
      </button>
    );
  }

  function renderPresets(
    connector: ConnectorInstance,
    items: CapabilityView[],
  ) {
    const active = matchPreset(items, new Set(grantedOf(connector.id)));
    const editable = isEditable(connector);
    const presets: { id: GrantPreset | "custom"; label: string }[] = [
      { id: "read", label: t.publishedAgents.studio.grantsPresetRead },
      { id: "schema", label: t.publishedAgents.studio.grantsPresetSchema },
      { id: "full", label: t.publishedAgents.studio.grantsPresetFull },
      { id: "custom", label: t.publishedAgents.studio.grantsPresetCustom },
    ];

    return (
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted-foreground text-[11px] font-medium">
          {t.publishedAgents.studio.grantsPresets}
        </span>
        {presets.map((preset) => {
          const isActive = active === preset.id;
          return (
            <Button
              key={preset.id}
              type="button"
              size="sm"
              variant={isActive ? "secondary" : "outline"}
              className={cn("h-7 px-2.5 text-xs", isActive && "font-semibold")}
              aria-pressed={isActive}
              disabled={!editable || preset.id === "custom"}
              onClick={() => {
                if (preset.id !== "custom") {
                  applyPreset(connector, preset.id);
                }
              }}
            >
              {preset.label}
            </Button>
          );
        })}
      </div>
    );
  }

  function renderGroupSection(
    connector: ConnectorInstance,
    group: CapabilityGroup,
  ) {
    const current = new Set(grantedOf(connector.id));
    const editableItems = group.items.filter((item) => !item.highRisk);
    const allGranted =
      editableItems.length > 0 &&
      editableItems.every((item) => current.has(item.id));
    const editable = isEditable(connector);

    return (
      <div key={group.key} className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-xs font-semibold tracking-wide uppercase">
            {categoryLabel(group.key)}
          </p>
          <span className="text-muted-foreground font-mono text-[11px]">
            {group.items.length}
          </span>
          {editableItems.length > 0 ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="text-muted-foreground h-6 px-2 text-[11px]"
              disabled={!editable}
              onClick={() => toggleGroup(connector, group)}
            >
              {allGranted
                ? t.publishedAgents.studio.grantsGroupClear
                : t.publishedAgents.studio.grantsGroupSelectAll}
            </Button>
          ) : null}
        </div>
        <div className="space-y-2">
          {group.items.map((capability) =>
            renderCapabilityRow(connector, capability),
          )}
        </div>
      </div>
    );
  }

  function renderMatrixCell(
    connector: ConnectorInstance,
    capability: CapabilityView,
  ) {
    const supported = (capabilityMap.get(connector.id) ?? []).some(
      (item) => item.id === capability.id,
    );
    if (!supported) {
      return (
        <span
          className="text-muted-foreground/60 inline-block text-center"
          aria-label={t.publishedAgents.studio.grantsMatrixNotSupported}
        >
          —
        </span>
      );
    }
    const checked = grantedKeys.has(grantKey(connector.id, capability.id));
    return (
      <button
        type="button"
        role="checkbox"
        aria-checked={checked}
        aria-label={`${connector.display_name ?? connector.name} ${capability.label}`}
        disabled={!isEditable(connector)}
        onClick={() => requestToggle(connector.id, capability, !checked)}
        className={cn(
          "hover:border-foreground/30 focus-visible:ring-ring/50 mx-auto flex size-8 items-center justify-center rounded-lg border transition-colors outline-none focus-visible:ring-3 disabled:cursor-not-allowed",
          checked && "border-foreground/35 bg-foreground/[0.04]",
        )}
      >
        <GrantCheckbox checked={checked} />
      </button>
    );
  }

  const activeItems = activeConnector
    ? (capabilityMap.get(activeConnector.id) ?? [])
    : [];
  const activeGroups = groupCapabilities(activeItems);
  const metadataMissing = activeItems.some((item) => item.metadataMissing);
  const viewTabs = [
    {
      id: "connector" as const,
      label: t.publishedAgents.studio.grantsViewByConnector,
    },
    {
      id: "capability" as const,
      label: t.publishedAgents.studio.grantsViewByCapability,
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b">
        <div
          role="tablist"
          aria-label={t.publishedAgents.studio.connectorsTitle}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
              return;
            }
            event.preventDefault();
            setView(view === "connector" ? "capability" : "connector");
          }}
          className="flex items-center gap-5"
        >
          {viewTabs.map((tab) => {
            const isActive = view === tab.id;
            return (
              <button
                key={tab.id}
                id={`grants-view-${tab.id}`}
                type="button"
                role="tab"
                aria-selected={isActive}
                aria-controls="grants-view-panel"
                onClick={() => setView(tab.id)}
                className={cn(
                  "focus-visible:ring-ring/50 -mb-px border-b-2 border-transparent pb-2.5 text-sm font-medium transition-colors outline-none focus-visible:ring-3",
                  isActive
                    ? "border-primary text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        <p className="text-muted-foreground pb-2.5 text-xs">
          {t.publishedAgents.studio.grantsPolicySummary(
            grantedKeys.size,
            [...capabilityMap.values()].reduce(
              (total, items) => total + items.length,
              0,
            ),
          )}
        </p>
      </div>

      {unpublishedDiff ? (
        <Alert className="border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100">
          <ShieldAlertIcon />
          <AlertTitle>
            {t.publishedAgents.studio.grantsUnpublishedTitle}
          </AlertTitle>
          <AlertDescription>
            <p>{t.publishedAgents.studio.grantsUnpublishedDescription}</p>
            <p className="mt-1 font-mono text-xs">
              {t.publishedAgents.studio.grantsUnpublishedSummary(
                unpublishedDiff.added.length,
                unpublishedDiff.removed.length,
              )}
            </p>
          </AlertDescription>
        </Alert>
      ) : null}

      {view === "connector" ? (
        <div
          id="grants-view-panel"
          role="tabpanel"
          aria-labelledby={`grants-view-${view}`}
          className="grid gap-4 lg:grid-cols-[248px_minmax(0,1fr)]"
        >
          <aside
            className="bg-card min-w-0 rounded-xl border p-1.5"
            aria-label={t.publishedAgents.studio.grantsViewByConnector}
          >
            <ul className="space-y-1">
              {connectors.map((connector) => {
                const summary = summaryOf(connector.id);
                const isActive = connector.id === activeConnector?.id;
                return (
                  <li key={connector.id}>
                    <button
                      type="button"
                      aria-current={isActive ? "true" : undefined}
                      onClick={() => setSelectedId(connector.id)}
                      className={cn(
                        "hover:bg-muted/60 focus-visible:ring-ring/50 w-full rounded-lg px-2.5 py-2 text-left transition-colors outline-none focus-visible:ring-3",
                        isActive && "bg-muted",
                        !isEditable(connector) && "opacity-65",
                      )}
                    >
                      <span className="flex items-center gap-1.5">
                        <span className="truncate text-sm font-medium">
                          {connector.display_name ?? connector.name}
                        </span>
                        {summary.highRisk > 0 ? (
                          <ShieldAlertIcon
                            className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
                            aria-label={t.publishedAgents.studio.grantsHighRiskGranted(
                              summary.highRisk,
                            )}
                          />
                        ) : null}
                      </span>
                      <span className="text-muted-foreground mt-0.5 block truncate font-mono text-[11px]">
                        {connectorTypes.find(
                          (candidate) => candidate.type === connector.type,
                        )?.display_name ?? connector.type}
                      </span>
                      <span className="text-muted-foreground mt-0.5 block truncate text-[11px]">
                        {t.publishedAgents.studio.grantsPolicySummary(
                          summary.granted,
                          summary.total,
                        )}
                        {summary.highRisk > 0
                          ? ` · ${t.publishedAgents.studio.grantsHighRiskGranted(
                              summary.highRisk,
                            )}`
                          : ""}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>

          {activeConnector ? (
            <section className="bg-card min-w-0 rounded-xl border p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="bg-muted flex size-9 shrink-0 items-center justify-center rounded-xl">
                    <DatabaseIcon className="size-4" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="truncate text-sm font-semibold">
                      {activeConnector.display_name ?? activeConnector.name}
                    </h3>
                    <p className="text-muted-foreground mt-0.5 truncate font-mono text-[11px]">
                      {connectorTypes.find(
                        (candidate) => candidate.type === activeConnector.type,
                      )?.display_name ?? activeConnector.type}{" "}
                      · {activeConnector.id}
                    </p>
                  </div>
                </div>
                {!isEditable(activeConnector) ? (
                  <Badge variant="outline" className="text-muted-foreground">
                    {t.publishedAgents.studio.disabledConnector}
                  </Badge>
                ) : null}
              </div>

              {activeItems.length === 0 ? (
                <p className="text-muted-foreground mt-6 text-sm">
                  {t.publishedAgents.studio.grantsEmptyCapabilities}
                </p>
              ) : (
                <div className="mt-4 space-y-5">
                  {renderPresets(activeConnector, activeItems)}
                  {activeGroups.groups.map((group) =>
                    renderGroupSection(activeConnector, group),
                  )}
                  <div className="bg-muted/20 space-y-3 rounded-lg border border-dashed p-3">
                    <div className="flex items-start gap-2">
                      <ShieldAlertIcon className="mt-0.5 size-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                      <div>
                        <p className="text-xs font-semibold">
                          {t.publishedAgents.studio.grantsHighRiskTitle}
                        </p>
                        <p className="text-muted-foreground mt-0.5 text-[11px] leading-5">
                          {t.publishedAgents.studio.grantsHighRiskDescription}
                        </p>
                      </div>
                    </div>
                    {activeGroups.highRisk.length === 0 ? (
                      <p className="text-muted-foreground text-[11px]">
                        {t.publishedAgents.studio.grantsHighRiskEmpty}
                      </p>
                    ) : (
                      activeGroups.highRisk.map((group) =>
                        renderGroupSection(activeConnector, group),
                      )
                    )}
                  </div>
                  {metadataMissing ? (
                    <p className="text-muted-foreground text-[11px]">
                      {t.publishedAgents.studio.grantsMetadataNotice}
                    </p>
                  ) : null}
                </div>
              )}
            </section>
          ) : null}
        </div>
      ) : (
        <div
          id="grants-view-panel"
          role="tabpanel"
          aria-labelledby={`grants-view-${view}`}
          className="bg-card overflow-x-auto rounded-xl border"
        >
          <table className="w-full min-w-[640px] border-collapse text-sm">
            <thead>
              <tr className="border-b">
                <th
                  scope="col"
                  className="text-muted-foreground px-3 py-2.5 text-left text-[11px] font-semibold tracking-wide uppercase"
                >
                  {t.publishedAgents.studio.grantsMatrixPermissionColumn}
                </th>
                {connectors.map((connector) => (
                  <th
                    key={connector.id}
                    scope="col"
                    className="px-2 py-2.5 text-center align-bottom font-medium"
                  >
                    <div className="flex flex-col items-center gap-1">
                      <span className="max-w-32 truncate text-xs">
                        {connector.display_name ?? connector.name}
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="text-muted-foreground h-6 px-1.5 text-[11px]"
                        aria-label={t.publishedAgents.studio.grantsMatrixSelectAll(
                          connector.display_name ?? connector.name,
                        )}
                        title={t.publishedAgents.studio.grantsGroupSelectAll}
                        disabled={!isEditable(connector)}
                        onClick={() => selectAllForConnector(connector.id)}
                      >
                        <CheckCheckIcon className="size-3.5" />
                      </Button>
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matrixRows.map((capability) => (
                <tr key={capability.id} className="border-b last:border-0">
                  <th scope="row" className="px-3 py-2 text-left font-normal">
                    <div className="flex flex-wrap items-center gap-2">
                      {capability.highRisk ? (
                        <ShieldAlertIcon
                          className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
                          aria-label={
                            t.publishedAgents.studio.grantsHighRiskBadge
                          }
                        />
                      ) : null}
                      {capability.highRisk ? (
                        <span className="text-xs">{capability.label}</span>
                      ) : (
                        <button
                          type="button"
                          className="focus-visible:ring-ring/50 rounded text-xs outline-none hover:underline focus-visible:ring-3"
                          aria-label={t.publishedAgents.studio.grantsMatrixToggleRow(
                            capability.label,
                          )}
                          onClick={() => toggleRow(capability)}
                        >
                          {capability.label}
                        </button>
                      )}
                      {capability.highRisk ? (
                        <Badge
                          variant="outline"
                          className="border-amber-300 text-[10px] text-amber-700 dark:border-amber-900 dark:text-amber-300"
                        >
                          {t.publishedAgents.studio.grantsHighRiskBadge}
                        </Badge>
                      ) : null}
                    </div>
                    <p className="text-muted-foreground mt-0.5 text-[11px]">
                      {categoryLabel(capability.groupKey)}
                    </p>
                  </th>
                  {connectors.map((connector) => (
                    <td key={connector.id} className="px-2 py-2 text-center">
                      {renderMatrixCell(connector, capability)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Dialog
        open={Boolean(pendingAction)}
        onOpenChange={(open) => {
          if (!open) {
            setPendingAction(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {pendingAction?.kind === "revoke"
                ? t.publishedAgents.studio.grantsHighRiskRevokeTitle
                : t.publishedAgents.studio.grantsHighRiskConfirmTitle}
            </DialogTitle>
            <DialogDescription>
              {pendingAction?.kind === "revoke"
                ? t.publishedAgents.studio.grantsHighRiskRevokeDescription(
                    pendingAction.capabilityIds.length,
                    pendingConnectorLabel,
                  )
                : pendingAction
                  ? t.publishedAgents.studio.grantsHighRiskConfirmDescription(
                      pendingCapability?.label ?? pendingAction.capabilityId,
                      pendingConnectorLabel,
                    )
                  : null}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPendingAction(null)}>
              {t.common.cancel}
            </Button>
            <Button
              data-testid={
                pendingAction?.kind === "revoke"
                  ? "confirm-high-risk-revoke"
                  : "confirm-high-risk-grant"
              }
              onClick={() => {
                if (pendingAction?.kind === "grant") {
                  setCapability(
                    pendingAction.connectorId,
                    pendingAction.capabilityId,
                    true,
                  );
                } else if (pendingAction?.kind === "revoke") {
                  applyConnector(
                    pendingAction.connectorId,
                    pendingAction.nextCapabilityIds,
                  );
                }
                setPendingAction(null);
              }}
            >
              {pendingAction?.kind === "revoke"
                ? t.publishedAgents.studio.grantsHighRiskRevokeAction
                : t.publishedAgents.studio.grantsHighRiskConfirmAction}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
