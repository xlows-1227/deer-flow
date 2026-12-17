export type ConnectorStatus = "active" | "disabled" | "deleted" | "error";

export type ConnectorCredentialRef = {
  provider: "env" | "encrypted_db" | "inline";
  ref?: string | null;
  username?: string | null;
  password?: string | null;
  /**
   * Set by the backend for inline credentials to signal that a password is
   * already stored. The plaintext value is never returned to the client.
   */
  has_password?: boolean;
};

export type ConnectorCapabilityRisk = "low" | "medium" | "high";

/** 后端返回的按 locale 分组的文案表，例如 `{ "zh-CN": "...", "en-US": "..." }`。 */
export type LocalizedText = Record<string, string>;

/** 后端 `capability_definitions` 的能力元数据。 */
export type ConnectorCapabilityDefinition = {
  name: string;
  display_name: LocalizedText;
  description: LocalizedText;
  category: string;
  category_label?: LocalizedText;
  default_granted: boolean;
  risk: ConnectorCapabilityRisk;
};

export type ConnectorTypeDefinition = {
  type: string;
  category: string;
  display_name: string;
  auth_modes: string[];
  capabilities: string[];
  capability_definitions?: ConnectorCapabilityDefinition[];
  config_schema: Record<string, { type?: string; default?: unknown }>;
  credential_schema: Record<string, unknown>;
  default_policy: Record<string, unknown>;
};

export type ConnectorInstance = {
  id: string;
  tenant_id?: string | null;
  owner_id?: string | null;
  name: string;
  display_name?: string | null;
  type: string;
  status: ConnectorStatus;
  config: Record<string, unknown>;
  credential?: ConnectorCredentialRef | null;
  default_policy: Record<string, unknown>;
  health: Record<string, unknown>;
  last_tested_at?: string | null;
  last_used_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type ConnectorCreateInput = {
  name: string;
  display_name?: string | null;
  type: string;
  config: Record<string, unknown>;
  credential: ConnectorCredentialRef;
  default_policy?: Record<string, unknown>;
};

export type ConnectorUpdateInput = Partial<{
  name: string;
  display_name: string | null;
  config: Record<string, unknown>;
  credential: ConnectorCredentialRef;
  default_policy: Record<string, unknown>;
}>;

export type ConnectorConfigTestInput = {
  config: Record<string, unknown>;
  credential?: ConnectorCredentialRef;
  default_policy?: Record<string, unknown>;
};

export type ConnectorTestResult = {
  status: "ok" | "error";
  latency_ms?: number | null;
  message?: string | null;
  capabilities: string[];
};
