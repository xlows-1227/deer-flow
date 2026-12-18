"use client";

import {
  AlertTriangleIcon,
  BookOpenIcon,
  CheckCircleIcon,
  ChevronDownIcon,
  Code2Icon,
  Edit3Icon,
  Loader2Icon,
  MoreHorizontalIcon,
  PlusIcon,
  SearchIcon,
  Share2Icon,
  SparklesIcon,
  Trash2Icon,
  UploadIcon,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { SkillDetailDialog } from "@/components/workspace/skills/skill-detail-dialog";
import { SkillShareDialog } from "@/components/workspace/skills/skill-share-dialog";
import { Tooltip } from "@/components/workspace/tooltip";
import { useAuth } from "@/core/auth/AuthProvider";
import { isAdminUser } from "@/core/auth/types";
import { useI18n } from "@/core/i18n/hooks";
import {
  useDeleteCustomSkill,
  useEnableSkill,
  useSkills,
} from "@/core/skills/hooks";
import type { Skill } from "@/core/skills/type";

const FILTERS = ["all", "public", "custom"] as const;

type SkillFilter = (typeof FILTERS)[number];

export default function WorkspaceSkillsPage() {
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = isAdminUser(user);
  const { skills, isLoading, error } = useSkills();
  const { mutate: enableSkill, isPending } = useEnableSkill();
  const { mutateAsync: deleteCustomSkill, isPending: isDeleting } =
    useDeleteCustomSkill();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<SkillFilter>("all");
  const [selectedSkill, setSelectedSkill] = useState<Skill | null>(null);
  const [shareSkill, setShareSkill] = useState<Skill | null>(null);
  const filterLabels: Record<SkillFilter, string> = {
    all: t.skillsPage.filterAll,
    public: t.common.public,
    custom: t.common.custom,
  };

  const visibleSkills = useMemo(
    () =>
      isAdmin
        ? skills
        : skills.filter(
            (skill) => skill.enabled || skill.category === "custom",
          ),
    [isAdmin, skills],
  );

  const filteredSkills = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return visibleSkills.filter((skill) => {
      const matchesFilter = filter === "all" || skill.category === filter;
      const matchesQuery =
        !normalizedQuery ||
        (skill.display_name ?? skill.name)
          .toLowerCase()
          .includes(normalizedQuery) ||
        skill.name.toLowerCase().includes(normalizedQuery) ||
        (skill.description_zh ?? skill.description)
          .toLowerCase()
          .includes(normalizedQuery);
      return matchesFilter && matchesQuery;
    });
  }, [filter, query, visibleSkills]);

  const enabledCount = visibleSkills.filter((skill) => skill.enabled).length;
  const customCount = visibleSkills.filter(
    (skill) => skill.category === "custom",
  ).length;

  async function handleDeleteSkill(skill: Skill) {
    if (skill.category !== "custom") return;
    if (
      !window.confirm(
        t.skillsPage.deleteConfirm(skill.display_name ?? skill.name),
      )
    ) {
      return;
    }
    try {
      await deleteCustomSkill(skill.name);
      toast.success(t.skillsPage.deleteSuccess);
      if (selectedSkill?.name === skill.name) {
        setSelectedSkill(null);
      }
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : t.skillsPage.deleteFailed,
      );
    }
  }

  return (
    <div className="flex size-full flex-col bg-[#fafafa]">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-4 border-b border-gray-200 bg-white px-6 py-4">
        <div>
          <h1 className="text-xl font-semibold text-gray-900">
            {t.skillsPage.title}
          </h1>
          <p className="mt-1 text-sm text-gray-500">
            {t.skillsPage.description}
          </p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button>
              <PlusIcon className="h-4 w-4" />
              {t.skillsPage.newSkill}
              <ChevronDownIcon className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-48">
            <DropdownMenuItem asChild>
              <Link href="/workspace/skills/create">
                <PlusIcon className="h-4 w-4" />
                {t.skillsPage.quickCreate}
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href="/workspace/skills/ai-create/new">
                <SparklesIcon className="h-4 w-4" />
                {t.skillsPage.chatCreate}
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href="/workspace/skills/upload">
                <UploadIcon className="h-4 w-4" />
                {t.skillsPage.uploadZip}
              </Link>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>

      <main className="flex-1 overflow-y-auto p-6">
        <div className="mx-auto flex w-full max-w-6xl flex-col gap-5">
          <div className="grid gap-3 sm:grid-cols-3">
            <Card className="rounded-lg border-gray-200 bg-white py-4 shadow-none">
              <CardContent className="flex items-center gap-3 px-4">
                <BookOpenIcon className="h-5 w-5 text-blue-600" />
                <div>
                  <div className="text-2xl font-semibold">{skills.length}</div>
                  <div className="text-xs text-gray-500">
                    {t.skillsPage.totalSkills}
                  </div>
                </div>
              </CardContent>
            </Card>
            <Card className="rounded-lg border-gray-200 bg-white py-4 shadow-none">
              <CardContent className="flex items-center gap-3 px-4">
                <CheckCircleIcon className="h-5 w-5 text-emerald-600" />
                <div>
                  <div className="text-2xl font-semibold">{enabledCount}</div>
                  <div className="text-xs text-gray-500">
                    {t.skillsPage.enabledSkills}
                  </div>
                </div>
              </CardContent>
            </Card>
            <Card className="rounded-lg border-gray-200 bg-white py-4 shadow-none">
              <CardContent className="flex items-center gap-3 px-4">
                <Code2Icon className="h-5 w-5 text-gray-600" />
                <div>
                  <div className="text-2xl font-semibold">{customCount}</div>
                  <div className="text-xs text-gray-500">{t.common.custom}</div>
                </div>
              </CardContent>
            </Card>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Tabs
              value={filter}
              onValueChange={(value) => setFilter(value as SkillFilter)}
            >
              <TabsList className="rounded-lg bg-gray-100">
                {FILTERS.map((value) => (
                  <TabsTrigger key={value} value={value}>
                    {filterLabels[value]}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            <div className="relative ml-auto w-full sm:w-80">
              <SearchIcon className="absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-gray-400" />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t.skillsPage.searchPlaceholder}
                className="h-10 rounded-lg border-gray-200 bg-white pl-9"
              />
            </div>
          </div>

          {isLoading ? (
            <div className="flex h-40 items-center justify-center text-sm text-gray-500">
              {t.skillsPage.loading}
            </div>
          ) : error ? (
            <Card className="rounded-lg border-red-200 bg-white p-6 text-sm text-red-600 shadow-none">
              {t.skillsPage.loadFailed}：{error.message}
            </Card>
          ) : filteredSkills.length === 0 ? (
            <Card className="rounded-lg border-gray-200 bg-white p-10 text-center shadow-none">
              <p className="font-medium text-gray-900">
                {t.skillsPage.emptyTitle}
              </p>
              <p className="mt-1 text-sm text-gray-500">
                {t.skillsPage.emptyDescription}
              </p>
            </Card>
          ) : (
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {filteredSkills.map((skill) => (
                <Card
                  key={skill.name}
                  role="button"
                  tabIndex={0}
                  className="flex h-full cursor-pointer flex-col rounded-lg border-gray-200 bg-white shadow-none transition-colors hover:border-gray-300 hover:bg-gray-50/70"
                  onClick={() => setSelectedSkill(skill)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      setSelectedSkill(skill);
                    }
                  }}
                >
                  <CardHeader className="flex-1 gap-3">
                    <CardTitle className="min-w-0 truncate pr-2 text-base">
                      {skill.display_name ?? skill.name}
                    </CardTitle>
                    <CardDescription className="line-clamp-3 min-w-0">
                      {skill.description}
                    </CardDescription>
                    <CardAction>
                      <div onClick={(event) => event.stopPropagation()}>
                        {skill.can_edit === false ? (
                          <Tooltip content={t.skillsPage.ownerManagedHint}>
                            <span className="inline-flex">
                              <Switch checked={skill.enabled} disabled />
                            </span>
                          </Tooltip>
                        ) : (
                          <Switch
                            checked={skill.enabled}
                            disabled={
                              isPending ||
                              (skill.category === "public" && !isAdmin)
                            }
                            onCheckedChange={(enabled) =>
                              enableSkill({ skillName: skill.name, enabled })
                            }
                          />
                        )}
                      </div>
                    </CardAction>
                  </CardHeader>
                  <CardFooter className="mt-auto flex items-center justify-between gap-2 pt-0">
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                      <Badge variant="secondary">
                        {skill.category === "public"
                          ? t.common.public
                          : skill.category === "custom"
                            ? t.common.custom
                            : skill.category}
                      </Badge>
                      {skill.license ? (
                        <Badge variant="outline">{skill.license}</Badge>
                      ) : null}
                      {skill.category === "custom" &&
                      skill.security_status === "unscanned" ? (
                        <Badge
                          variant="outline"
                          className="border-amber-300 bg-amber-50 text-amber-900"
                          title={t.skillsPage.unscannedHint}
                        >
                          {t.skillsPage.unscanned}
                        </Badge>
                      ) : null}
                      {skill.category === "custom" &&
                      skill.security_status === "failed" ? (
                        <Badge
                          variant="destructive"
                          className="gap-1"
                          title={
                            skill.security_reason ??
                            t.skillsPage.securityFailedHint
                          }
                        >
                          <AlertTriangleIcon className="size-3" />
                          {t.skillsPage.securityFailed}
                        </Badge>
                      ) : null}
                      {skill.category === "custom" &&
                      skill.security_status === "overridden" ? (
                        <Badge
                          variant="outline"
                          className="border-amber-300 bg-amber-50 text-amber-900"
                          title={t.skillsPage.securityOverriddenHint}
                        >
                          {t.skillsPage.securityOverridden}
                        </Badge>
                      ) : null}
                    </div>
                    {skill.category === "custom" &&
                    user &&
                    skill.owner_user_id?.toLowerCase() ===
                      user.id.toLowerCase() ? (
                      <div onClick={(event) => event.stopPropagation()}>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              className="size-8 text-gray-500 hover:bg-white hover:text-gray-900"
                              aria-label={t.skillsPage.actionsLabel(
                                skill.display_name ?? skill.name,
                              )}
                            >
                              {isDeleting ? (
                                <Loader2Icon className="size-4 animate-spin" />
                              ) : (
                                <MoreHorizontalIcon className="size-4" />
                              )}
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="w-36">
                            <DropdownMenuItem asChild>
                              <Link
                                href={`/workspace/skills/editor/${encodeURIComponent(skill.name)}`}
                              >
                                <Edit3Icon className="size-4" />
                                {t.common.edit}
                              </Link>
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              variant="destructive"
                              disabled={isDeleting}
                              onClick={() => void handleDeleteSkill(skill)}
                            >
                              <Trash2Icon className="size-4" />
                              {t.common.delete}
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              onClick={() => setShareSkill(skill)}
                            >
                              <Share2Icon className="size-4" />
                              {t.common.share}
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </div>
                    ) : null}
                  </CardFooter>
                </Card>
              ))}
            </div>
          )}
        </div>
      </main>

      <SkillDetailDialog
        skill={selectedSkill}
        onClose={() => setSelectedSkill(null)}
      />

      <SkillShareDialog
        skillName={shareSkill?.name ?? null}
        skillDisplayName={shareSkill?.display_name ?? shareSkill?.name ?? null}
        ownerUserId={shareSkill?.owner_user_id ?? null}
        open={!!shareSkill}
        onClose={() => setShareSkill(null)}
      />
    </div>
  );
}
