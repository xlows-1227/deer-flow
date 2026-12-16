import { describe, expect, test } from "vitest";

import { isSkillUsable } from "@/core/skills/availability";
import type { Skill } from "@/core/skills/type";

function makeSkill(overrides: Partial<Skill> = {}): Skill {
  return {
    name: "demo",
    description: "",
    display_name: null,
    description_zh: null,
    category: "custom",
    license: null,
    enabled: true,
    ...overrides,
  };
}

describe("isSkillUsable", () => {
  test("rejects a skill missing from the list", () => {
    expect(isSkillUsable(undefined)).toBe(false);
    expect(isSkillUsable(null)).toBe(false);
  });

  test("accepts an enabled skill", () => {
    expect(isSkillUsable(makeSkill())).toBe(true);
  });

  test("rejects a disabled owned skill", () => {
    expect(isSkillUsable(makeSkill({ enabled: false, can_edit: true }))).toBe(
      false,
    );
  });

  test("rejects a shared skill whose global toggle is off", () => {
    expect(
      isSkillUsable(
        makeSkill({ enabled: false, can_edit: false, owner_user_id: "u-1" }),
      ),
    ).toBe(false);
  });

  test("accepts a shared skill whose global toggle is on", () => {
    expect(
      isSkillUsable(
        makeSkill({ enabled: true, can_edit: false, owner_user_id: "u-1" }),
      ),
    ).toBe(true);
  });
});
