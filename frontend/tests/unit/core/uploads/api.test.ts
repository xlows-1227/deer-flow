import { beforeEach, describe, expect, test, vi } from "vitest";

const fetchMock = vi.fn();

vi.mock("@/core/api/fetcher", () => ({
  fetch: fetchMock,
}));

vi.mock("@/core/config", () => ({
  getBackendBaseURL: () => "http://localhost:8001",
}));

beforeEach(() => {
  fetchMock.mockReset();
});

function failedResponse(body: unknown, status = 413): Response {
  return {
    ok: false,
    status,
    json: async () => body,
  } as unknown as Response;
}

async function uploadExpectingError(body: unknown): Promise<string> {
  fetchMock.mockResolvedValue(failedResponse(body));
  const { uploadFiles } = await import("@/core/uploads/api");
  const file = new File(["x"], "huge.png", { type: "image/png" });
  try {
    await uploadFiles("thread-1", [file]);
  } catch (error) {
    return (error as Error).message;
  }
  throw new Error("uploadFiles should have thrown");
}

describe("uploads api error detail", () => {
  test("keeps a plain string detail unchanged", async () => {
    await expect(
      uploadExpectingError({ detail: "Too many files: maximum is 10" }),
    ).resolves.toBe("Too many files: maximum is 10");
  });

  test("uses the message field of a structured detail object", async () => {
    const message =
      "单图最大支持20MB，请重新上传：huge.png 实际 22020096 字节，单图上限 20971520 字节";
    await expect(
      uploadExpectingError({
        detail: {
          code: "image_too_large",
          message,
          filename: "huge.png",
          size: 22020096,
          max_size: 20971520,
        },
      }),
    ).resolves.toBe(message);
  });

  test("falls back to the default text when the detail object has no message", async () => {
    await expect(
      uploadExpectingError({ detail: { code: "image_too_large" } }),
    ).resolves.toBe("Upload failed");
  });
});
