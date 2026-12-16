"use client";

import { EyeIcon, SparklesIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Item,
  ItemActions,
  ItemTitle,
  ItemContent,
  ItemDescription,
} from "@/components/ui/item";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { SkillDetailDialog } from "@/components/workspace/skills/skill-detail-dialog";
import { Tooltip } from "@/components/workspace/tooltip";
import { useAuth } from "@/core/auth/AuthProvider";
import { isAdminUser } from "@/core/auth/types";
import { useI18n } from "@/core/i18n/hooks";
import { useEnableSkill, useSkills } from "@/core/skills/hooks";
import type { Skill } from "@/core/skills/type";
import { env } from "@/env";

import { SettingsSection } from "./settings-section";

export function SkillSettingsPage({ onClose }: { onClose?: () => void } = {}) {
  const { t } = useI18n();
  const { skills, isLoading, error } = useSkills();
  return (
    <SettingsSection
      title={t.settings.skills.title}
      description={t.settings.skills.description}
    >
      {isLoading ? (
        <div className="text-muted-foreground text-sm">{t.common.loading}</div>
      ) : error ? (
        <div>Error: {error.message}</div>
      ) : (
        <SkillSettingsList skills={skills} onClose={onClose} />
      )}
    </SettingsSection>
  );
}

function SkillSettingsList({
  skills,
  onClose,
}: {
  skills: Skill[];
  onClose?: () => void;
}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = isAdminUser(user);
  const router = useRouter();
  const [filter, setFilter] = useState<string>("public");
  const [selectedSkill, setSelectedSkill] = useState<Skill | null>(null);
  const { mutate: enableSkill } = useEnableSkill();
  const filteredSkills = useMemo(() => {
    const visibleSkills = isAdmin
      ? skills
      : skills.filter((skill) => skill.enabled || skill.category === "custom");
    return visibleSkills.filter((skill) => skill.category === filter);
  }, [filter, isAdmin, skills]);
  const handleCreateSkill = () => {
    onClose?.();
    router.push("/workspace/chats/new?mode=skill");
  };
  return (
    <div className="flex w-full flex-col gap-4">
      <header className="flex justify-between">
        <div className="flex gap-2">
          <Tabs defaultValue="public" onValueChange={setFilter}>
            <TabsList variant="line">
              <TabsTrigger value="public">{t.common.public}</TabsTrigger>
              <TabsTrigger value="custom">{t.common.custom}</TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
        <div>
          <Button size="sm" onClick={handleCreateSkill}>
            <SparklesIcon className="size-4" />
            {t.settings.skills.createSkill}
          </Button>
        </div>
      </header>
      {filteredSkills.length === 0 && (
        <EmptySkill onCreateSkill={handleCreateSkill} />
      )}
      {filteredSkills.length > 0 &&
        filteredSkills.map((skill) => {
          // Shared (read-only) skills are managed by their owner; toggling
          // them would hit a 404 on the backend.
          const sharedReadOnly = skill.can_edit === false;
          const enableSwitch = (
            <Switch
              checked={skill.enabled}
              disabled={
                env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" ||
                (skill.category === "public" && !isAdmin) ||
                sharedReadOnly
              }
              onCheckedChange={(checked) =>
                enableSkill({ skillName: skill.name, enabled: checked })
              }
            />
          );
          return (
            <Item className="w-full" variant="outline" key={skill.name}>
              <ItemContent>
                <ItemTitle>
                  <div className="flex items-center gap-2">
                    {skill.display_name ?? skill.name}
                  </div>
                </ItemTitle>
                <ItemDescription className="line-clamp-4">
                  {skill.description}
                </ItemDescription>
              </ItemContent>
              <ItemActions className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 text-xs text-gray-500 hover:text-gray-900"
                  onClick={() => setSelectedSkill(skill)}
                >
                  <EyeIcon className="h-3.5 w-3.5" />
                  {t.common.view}
                </Button>
                {sharedReadOnly ? (
                  <Tooltip content={t.settings.skills.ownerManaged}>
                    <span className="inline-flex">{enableSwitch}</span>
                  </Tooltip>
                ) : (
                  enableSwitch
                )}
              </ItemActions>
            </Item>
          );
        })}

      <SkillDetailDialog
        skill={selectedSkill}
        onClose={() => setSelectedSkill(null)}
      />
    </div>
  );
}

function EmptySkill({ onCreateSkill }: { onCreateSkill: () => void }) {
  const { t } = useI18n();
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <SparklesIcon />
        </EmptyMedia>
        <EmptyTitle>{t.settings.skills.emptyTitle}</EmptyTitle>
        <EmptyDescription>
          {t.settings.skills.emptyDescription}
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button onClick={onCreateSkill}>{t.settings.skills.emptyButton}</Button>
      </EmptyContent>
    </Empty>
  );
}
