"use client";

import {
  AlertTriangleIcon,
  DownloadIcon,
  FileLockIcon,
  Share2Icon,
} from "lucide-react";
import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";
import { Streamdown } from "streamdown";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SecurityOverridePanel } from "@/components/workspace/skills/security-override-panel";
import { stripSkillFrontmatter } from "@/components/workspace/skills/skill-create-utils";
import { SkillShareDialog } from "@/components/workspace/skills/skill-share-dialog";
import { useAuth } from "@/core/auth/AuthProvider";
import { isAdminUser } from "@/core/auth/types";
import {
  dismissSkillSecurityWarnings,
  loadSkillSecurityReport,
  overrideSkillSecurity,
  revokeSkillSecurityOverride,
} from "@/core/skills/api";
import { useCustomSkill, usePublicSkill } from "@/core/skills/hooks";
import { securityCategoryInfo } from "@/core/skills/security-category";
import type {
  Skill,
  SkillSecurityReport,
} from "@/core/skills/type";
import type { SkillSecurityWarning } from "@/core/skills/type";
import { untrustedMarkdownPlugins } from "@/core/streamdown";
import { cn } from "@/lib/utils";

function prepareSkillPreviewContent(content: string) {
  let body = stripSkillFrontmatter(content);
  // Title is already shown in the dialog header — hide duplicate leading h1.
  body = body.replace(/^#\s+[^\n]+\n+/, "");
  return body.trimStart();
}

function SidebarSection({
  label,
  children,
  className,
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn(
        "rounded-lg border border-gray-200/80 bg-white px-4 py-3.5 shadow-sm",
        className,
      )}
    >
      <h4 className="text-[11px] font-semibold tracking-wider text-gray-400 uppercase">
        {label}
      </h4>
      <div className="mt-2">{children}</div>
    </section>
  );
}

export function SkillDetailDialog({
  skill,
  onClose,
}: {
  skill: Skill | null;
  onClose: () => void;
}) {
  const { user } = useAuth();
  const isAdmin = isAdminUser(user);
  const isCustom = skill?.category === "custom";
  const isPublic = skill?.category === "public";
  const canViewContent = isCustom || (isPublic && isAdmin);
  const isOwner = Boolean(isCustom && user && skill?.owner_user_id === user.id);
  const canShare = isCustom && (isOwner || isAdmin);
  const canDownload = isCustom && Boolean(skill?.download_url) && (isOwner || isAdmin);

  const [shareOpen, setShareOpen] = useState(false);
  const [securityReport, setSecurityReport] =
    useState<SkillSecurityReport | null>(null);
  const [isDismissing, setIsDismissing] = useState(false);
  const [isOverriding, setIsOverriding] = useState(false);
  const [showOverrideConfirm, setShowOverrideConfirm] = useState(false);

  useEffect(() => {
    if (!isCustom || !skill?.name) {
      setSecurityReport(null);
      return;
    }
    let cancelled = false;
    loadSkillSecurityReport(skill.name)
      .then((report) => {
        if (!cancelled) setSecurityReport(report);
      })
      .catch(() => {
        if (!cancelled) setSecurityReport(null);
      });
    return () => {
      cancelled = true;
    };
  }, [isCustom, skill?.name]);

  async function handleDismissWarnings(warnings: SkillSecurityWarning[]) {
    if (!skill?.name) return;
    setIsDismissing(true);
    try {
      await dismissSkillSecurityWarnings(
        skill.name,
        warnings.map((warning) => warning.code),
      );
      const report = await loadSkillSecurityReport(skill.name);
      setSecurityReport(report);
      toast.success("已忽略本次内容版本的告警");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "忽略告警失败");
    } finally {
      setIsDismissing(false);
    }
  }

  async function handleOverrideSecurity(reason?: string) {
    if (!skill?.name || isOverriding) return;
    setIsOverriding(true);
    try {
      const report = await overrideSkillSecurity(skill.name, reason);
      setSecurityReport(report);
      setShowOverrideConfirm(false);
      await refetchCustom();
      toast.success("已放行，该 Skill 在对话中可立即使用");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "放行失败");
    } finally {
      setIsOverriding(false);
    }
  }

  async function handleRevokeOverride() {
    if (!skill?.name || isOverriding) return;
    setIsOverriding(true);
    try {
      const report = await revokeSkillSecurityOverride(skill.name);
      setSecurityReport(report);
      await refetchCustom();
      toast.success("已撤销放行，该 Skill 重新停用");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "撤销放行失败");
    } finally {
      setIsOverriding(false);
    }
  }

  const {
    skill: customSkill,
    isLoading: isCustomLoading,
    error: customError,
    refetch: refetchCustom,
  } = useCustomSkill(isCustom ? skill.name : null);
  const {
    skill: publicSkill,
    isLoading: isPublicLoading,
    error: publicError,
  } = usePublicSkill(isPublic && isAdmin ? skill.name : null);

  const contentSkill = isCustom ? customSkill : publicSkill;
  const isLoading = isCustom ? isCustomLoading : isPublicLoading;
  const error = isCustom ? customError : publicError;
  const displaySkill = contentSkill ?? skill;

  const previewContent = useMemo(
    () =>
      contentSkill?.content
        ? prepareSkillPreviewContent(contentSkill.content)
        : "",
    [contentSkill?.content],
  );

  async function handleDownload(event: React.MouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    const url = displaySkill?.download_url;
    if (!url) return;
    try {
      const resp = await fetch(url, { credentials: "include" });
      if (!resp.ok) {
        let msg = `下载失败 (${resp.status})`;
        try {
          const errData = await resp.json();
          if (errData?.detail) msg = String(errData.detail);
        } catch {
          /* ignore */
        }
        throw new Error(msg);
      }
      const blob = await resp.blob();
      const disposition = resp.headers.get("Content-Disposition");
      let filename = `${displaySkill?.name ?? "skill"}.zip`;
      if (disposition) {
        const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
        if (utf8Match?.[1]) {
          try { filename = decodeURIComponent(utf8Match[1]); } catch { /* keep default */ }
        } else {
          const quotedMatch = /filename="([^"]+)"/i.exec(disposition);
          if (quotedMatch?.[1]) filename = quotedMatch[1];
          else {
            const simpleMatch = /filename=([^;]+)/i.exec(disposition);
            if (simpleMatch?.[1]) filename = simpleMatch[1].trim();
          }
        }
      }
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = filename;
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(objectUrl);
      toast.success("开始下载 Skill 压缩包");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "下载失败");
    }
  }

  function handleOpenShare(event: React.MouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    setShareOpen(true);
  }

  return (
    <Fragment>
      <Dialog open={!!skill} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex h-[86vh] max-h-[980px] w-[calc(100vw-2rem)] max-w-none flex-col overflow-hidden p-0 sm:max-w-6xl">
        <DialogHeader className="shrink-0 border-b border-gray-100 bg-white px-6 py-4 sm:px-8">
          <DialogTitle className="text-lg font-semibold tracking-tight sm:text-xl">
            {displaySkill?.display_name ?? displaySkill?.name ?? skill?.name}
          </DialogTitle>
          <DialogDescription className="sr-only">
            {displaySkill?.description ??
              skill?.description ??
              "查看 Skill 详情"}
          </DialogDescription>
        </DialogHeader>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <aside className="shrink-0 border-b border-gray-100 bg-gray-50/70 md:w-[min(100%,320px)] md:border-r md:border-b-0">
            <ScrollArea className="h-full max-h-[220px] md:max-h-none">
              <div className="space-y-3 p-4 sm:p-6">
                {!displaySkill ? (
                  <div className="text-sm text-gray-500">加载中...</div>
                ) : (
                  <>
                    <SidebarSection label="描述">
                      <p className="text-sm leading-relaxed text-gray-700">
                        {displaySkill.description}
                      </p>
                    </SidebarSection>
                    <SidebarSection label="分类">
                      <div className="flex flex-wrap gap-2">
                        <Badge variant="secondary">
                          {displaySkill.category === "public"
                            ? "公共"
                            : displaySkill.category === "custom"
                              ? "自定义"
                              : displaySkill.category}
                        </Badge>
                        {displaySkill.license ? (
                          <Badge variant="outline">
                            {displaySkill.license}
                          </Badge>
                        ) : null}
                      </div>
                    </SidebarSection>
                    <SidebarSection label="状态">
                      <div className="flex items-center gap-2 text-sm text-gray-700">
                        <span
                          className={cn(
                            "inline-block h-2 w-2 rounded-full",
                            displaySkill.enabled
                              ? "bg-emerald-500"
                              : "bg-gray-300",
                          )}
                        />
                        {displaySkill.enabled ? "已启用" : "已禁用"}
                      </div>
                    </SidebarSection>
                    {isCustom ? (
                      <SidebarSection label="安检状态">
                        {displaySkill.security_status === "failed" ? (
                          <div className="space-y-3">
                            <Badge
                              variant="destructive"
                              title={
                                displaySkill.security_reason ??
                                "模型安检未通过，当前 Skill 不会注入对话"
                              }
                              className="gap-1"
                            >
                              <AlertTriangleIcon className="size-3" />
                              安检失败
                            </Badge>
                            {canShare ? (
                              <div>
                                <Button
                                  type="button"
                                  size="sm"
                                  variant="destructive"
                                  onClick={() =>
                                    setShowOverrideConfirm((previous) => !previous)
                                  }
                                >
                                  我已知悉风险，仍要使用
                                </Button>
                                {showOverrideConfirm ? (
                                  <SecurityOverridePanel
                                    isSubmitting={isOverriding}
                                    onConfirm={handleOverrideSecurity}
                                    onCancel={() => setShowOverrideConfirm(false)}
                                  />
                                ) : null}
                              </div>
                            ) : null}
                          </div>
                        ) : displaySkill.security_status === "overridden" ? (
                          <div className="space-y-2">
                            <Badge
                              variant="outline"
                              className="border-amber-300 bg-amber-50 text-amber-900"
                            >
                              已人工放行
                            </Badge>
                            {securityReport?.override ? (
                              <p className="text-xs leading-5 text-gray-600">
                                {securityReport.override.actor.email ||
                                  securityReport.override.actor.user_id}
                                {" · "}
                                {new Date(
                                  securityReport.override.at,
                                ).toLocaleString()}
                                {securityReport.override.reason
                                  ? ` · ${securityReport.override.reason}`
                                  : ""}
                              </p>
                            ) : null}
                            {canShare ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={isOverriding}
                                onClick={() => void handleRevokeOverride()}
                              >
                                撤销放行
                              </Button>
                            ) : null}
                          </div>
                        ) : displaySkill.security_status === "unscanned" ? (
                          <Badge
                            variant="outline"
                            className="border-amber-300 bg-amber-50 text-amber-900"
                            title={
                              displaySkill.security_reason ??
                              "模型暂不可用，将在后台自动补扫"
                            }
                          >
                            未安检
                          </Badge>
                        ) : (
                          <span className="text-sm text-gray-600">
                            已通过
                          </span>
                        )}
                      </SidebarSection>
                    ) : null}
                    {isCustom && securityReport?.warnings.length ? (
                      <SidebarSection
                        label={`安全告警 (${securityReport.warnings.length})`}
                      >
                        <ul className="space-y-2">
                          {securityReport.warnings.map((warning, index) => {
                            const categoryInfo = securityCategoryInfo(
                              warning.category,
                            );
                            return (
                              <li
                                key={`${warning.code}-${warning.file}-${warning.line}-${index}`}
                                className="text-xs leading-5 text-gray-700"
                              >
                                <div className="flex flex-wrap items-center gap-1 font-medium text-amber-900">
                                  <span>{warning.code}</span>
                                  {categoryInfo ? (
                                    <span className="rounded bg-amber-100 px-1 text-[10px] font-semibold text-amber-900">
                                      {categoryInfo.label}
                                    </span>
                                  ) : null}
                                  {warning.decision === "block" ? (
                                    <span className="rounded bg-red-100 px-1 text-[10px] font-semibold text-red-700">
                                      触发停用
                                    </span>
                                  ) : null}
                                  {warning.file ? (
                                    <span>
                                      {warning.file}
                                      {warning.line ? `:${warning.line}` : ""}
                                    </span>
                                  ) : null}
                                  {warning.excerpt_hash ? (
                                    <span className="font-mono text-[10px] text-amber-700">
                                      #{warning.excerpt_hash}
                                    </span>
                                  ) : null}
                                </div>
                                <p>{warning.message}</p>
                                {categoryInfo ? (
                                  <p className="text-[11px] text-gray-500">
                                    {categoryInfo.advice}
                                  </p>
                                ) : null}
                              </li>
                            );
                          })}
                        </ul>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="mt-3 w-full justify-start"
                          disabled={isDismissing}
                          onClick={() =>
                            void handleDismissWarnings(securityReport.warnings)
                          }
                        >
                          忽略这些告警（仅当前内容版本）
                        </Button>
                      </SidebarSection>
                    ) : null}
                    {(isCustom && displaySkill?.owner_email) || canDownload || canShare ? (
                      <SidebarSection label="归属">
                        {isCustom && displaySkill?.owner_email && (
                          <div className="mb-3 flex gap-2 text-sm text-gray-700">
                            <span className="shrink-0 text-xs uppercase tracking-wider text-gray-400">
                              创建者：
                            </span>
                            <span className="min-w-0 flex-1 break-all leading-relaxed">
                              {displaySkill.owner_email}
                            </span>
                          </div>
                        )}
                        {isCustom &&
                          (displaySkill).shared_with !== undefined &&
                          ((displaySkill).shared_with?.length ?? 0) > 0 && (
                            <div className="mb-3 flex gap-2 text-sm text-gray-700">
                              <span className="shrink-0 text-xs uppercase tracking-wider text-gray-400">
                                已共享给：
                              </span>
                              <span className="min-w-0 flex-1">
                                {(displaySkill).shared_with.length} 人
                              </span>
                            </div>
                          )}
                        <div className="flex flex-col gap-2">
                          {canDownload && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={handleDownload}
                              className="w-full justify-start"
                            >
                              <DownloadIcon className="mr-2 size-3.5" />
                              下载 Skill
                            </Button>
                          )}
                          {canShare && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={handleOpenShare}
                              className="w-full justify-start"
                            >
                              <Share2Icon className="mr-2 size-3.5" />
                              管理共享
                            </Button>
                          )}
                        </div>
                      </SidebarSection>
                    ) : null}
                  </>
                )}
              </div>
            </ScrollArea>
          </aside>

          <div className="min-h-0 flex-1 bg-white">
            {canViewContent ? (
              <ScrollArea className="h-full">
                <div className="px-4 py-5 sm:px-8 sm:py-6">
                  {isLoading ? (
                    <div className="py-16 text-center text-sm text-gray-500">
                      加载内容中...
                    </div>
                  ) : error ? (
                    <div className="py-16 text-center text-sm text-red-600">
                      加载失败：
                      {error instanceof Error ? error.message : "未知错误"}
                    </div>
                  ) : contentSkill ? (
                    <div className="mx-auto w-full max-w-3xl">
                      {previewContent ? (
                        <Streamdown
                          {...untrustedMarkdownPlugins}
                          className={cn(
                            "size-full text-sm leading-relaxed text-gray-800",
                            "[&>*:first-child]:mt-0 [&>*:last-child]:mb-0",
                            "[&_h2]:mt-8 [&_h2]:mb-3 [&_h2]:text-base [&_h2]:font-semibold [&_h2]:text-gray-900",
                            "[&_h3]:mt-6 [&_h3]:mb-2 [&_h3]:text-sm [&_h3]:font-semibold [&_h3]:text-gray-900",
                            "[&_p]:my-3 [&_p]:leading-relaxed",
                            "[&_ol]:my-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:my-3 [&_ul]:list-disc [&_ul]:pl-5",
                            "[&_li]:my-1 [&_li]:leading-relaxed",
                            "[&_code]:rounded [&_code]:bg-gray-100 [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[0.85em]",
                            "[&_pre]:my-4 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:border [&_pre]:border-gray-200 [&_pre]:bg-gray-50 [&_pre]:p-4",
                            "[&_pre_code]:bg-transparent [&_pre_code]:p-0",
                            "[&_blockquote]:my-4 [&_blockquote]:border-l-4 [&_blockquote]:border-gray-200 [&_blockquote]:pl-4 [&_blockquote]:text-gray-600",
                            "[&_hr]:my-6 [&_hr]:border-gray-200",
                          )}
                        >
                          {previewContent}
                        </Streamdown>
                      ) : (
                        <div className="py-16 text-center text-sm text-gray-500">
                          暂无正文内容
                        </div>
                      )}
                    </div>
                  ) : null}
                </div>
              </ScrollArea>
            ) : (
              <div className="flex h-full flex-col items-center justify-center gap-4 px-6 text-gray-400">
                <FileLockIcon className="h-12 w-12" />
                <p className="text-center text-sm">
                  公共 Skill 的详细文件内容仅管理员可查看
                </p>
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>

    <SkillShareDialog
      skillName={isCustom ? skill?.name ?? null : null}
      skillDisplayName={
        isCustom ? (displaySkill?.display_name ?? displaySkill?.name ?? null) : null
      }
      ownerUserId={isCustom ? (displaySkill!).owner_user_id ?? null : null}
      open={shareOpen}
      onClose={() => setShareOpen(false)}
    />
    </Fragment>
  );
}
