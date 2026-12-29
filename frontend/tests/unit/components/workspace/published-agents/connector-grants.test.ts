import { describe, expect, it } from "vitest";

import {
  highRiskRevocations,
  type CapabilityView,
} from "@/components/workspace/published-agents/connector-grants";

function capability(
  id: string,
  options: { highRisk?: boolean; groupKey?: string } = {},
): CapabilityView {
  return {
    id,
    label: id,
    description: null,
    groupKey: options.groupKey ?? "query",
    highRisk: options.highRisk ?? false,
    risk: options.highRisk ? "high" : "low",
    metadataMissing: false,
  };
}

describe("highRiskRevocations", () => {
  const items = [
    capability("database.query"),
    capability("database.schema"),
    capability("database.system_catalog", { highRisk: true }),
  ];

  it("reports a granted high-risk capability that the new list drops", () => {
    const revoked = highRiskRevocations(
      items,
      ["database.query", "database.system_catalog"],
      ["database.query"],
    );

    expect(revoked).toEqual(["database.system_catalog"]);
  });

  it("reports nothing when the high-risk capability is kept", () => {
    const revoked = highRiskRevocations(
      items,
      ["database.query", "database.system_catalog"],
      ["database.query", "database.system_catalog"],
    );

    expect(revoked).toEqual([]);
  });

  it("never reports capabilities that are not high-risk", () => {
    const revoked = highRiskRevocations(
      items,
      ["database.query", "database.schema"],
      [],
    );

    expect(revoked).toEqual([]);
  });

  it("reports nothing when no high-risk capability was granted", () => {
    const revoked = highRiskRevocations(items, ["database.query"], []);

    expect(revoked).toEqual([]);
  });
});
