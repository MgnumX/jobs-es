import { describe, expect, test } from "bun:test";
import { COOLDOWN_MS, KV_KEY, throttleRemaining } from "../src/index";

describe("throttleRemaining", () => {
  const now = Date.parse("2026-12-19T12:00:00Z");

  test("sin histórico -> permitido (0)", () => {
    expect(throttleRemaining(null, now)).toBe(0);
    expect(throttleRemaining(undefined, now)).toBe(0);
    expect(throttleRemaining("", now)).toBe(0);
  });

  test("recién refrescado -> cooldown completo", () => {
    expect(throttleRemaining("2026-12-19T12:00:00Z", now)).toBe(COOLDOWN_MS);
  });

  test("a mitad de cooldown -> restante exacto", () => {
    const mid = new Date(now - COOLDOWN_MS / 2).toISOString();
    expect(throttleRemaining(mid, now)).toBe(COOLDOWN_MS / 2);
  });

  test("cooldown vencido -> 0, nunca negativo", () => {
    const old = new Date(now - COOLDOWN_MS - 5000).toISOString();
    expect(throttleRemaining(old, now)).toBe(0);
  });

  test("timestamp corrupto -> permitido (fail-open en throttle, no en dispatch)", () => {
    expect(throttleRemaining("{broken", now)).toBe(0);
    expect(throttleRemaining("2026-13-45T99:99", now)).toBe(0);
  });

  test("reloj del visitante no aplica: el server usa su Date.now() (documentado)", () => {
    // throttleRemaining es pura; quien llama pasa Date.now() del Worker
    expect(throttleRemaining("2026-12-19T11:59:59Z", now)).toBe(COOLDOWN_MS - 1000);
  });
});

describe("constantes de contrato", () => {
  test("KV key y cooldown", () => {
    expect(KV_KEY).toBe("last_refresh");
    expect(COOLDOWN_MS).toBe(3600000);
  });
});