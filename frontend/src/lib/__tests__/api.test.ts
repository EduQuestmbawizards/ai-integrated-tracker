import { describe, expect, it } from "vitest";
import { ApiError } from "../api";

describe("ApiError", () => {
  it("stores message and HTTP status", () => {
    const err = new ApiError("Forbidden", 403);
    expect(err.message).toBe("Forbidden");
    expect(err.status).toBe(403);
    expect(err).toBeInstanceOf(Error);
  });
});
