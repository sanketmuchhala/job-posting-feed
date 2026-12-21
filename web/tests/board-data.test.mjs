// The homepage loads data/board/cs.json first and data/board/other.json only for non-CS views.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chooseSource, createBoardSource } from "../assets/js/api.js";
import { decodeBoard } from "../assets/js/board-data.js";
import { createStaticSource } from "../assets/js/static-source.js";
import { parseState } from "../assets/js/state.js";
import { NOW, makeData, packBoard } from "./fixture.mjs";

const PARITY = JSON.parse(readFileSync(new URL("./board-v1.json", import.meta.url), "utf8"));

test("decodes ingest/board_split.py output to exactly what Python decodes", () => {
  for (const part of ["cs", "other"]) {
    assert.deepEqual(decodeBoard(PARITY[part]), PARITY.expected[part]);
  }
  assert.throws(() => decodeBoard({ format: "board-0" }), /unknown board data format/);
});

function server() {
  const asked = [];
  const fetchImpl = async (url) => {
    asked.push(url);
    if (url.endsWith("data/jobs.json")) throw new Error("the board must not download data/jobs.json");
    const part = url.endsWith("/cs.json") ? "cs" : url.endsWith("/other.json") ? "other" : null;
    if (!part) return new Response("not found", { status: 404 });
    return Response.json(packBoard(makeData(), part));
  };
  return { asked, fetchImpl };
}

test("the default view downloads only cs.json; other.json waits for a non-CS view", async () => {
  const { asked, fetchImpl } = server();
  const source = createBoardSource(fetchImpl, { now: () => NOW });
  const body = await source.search(parseState(""));
  assert.deepEqual(asked, ["data/board/cs.json"]);
  assert.ok(body.results.length > 0 && body.results.every((j) => j.classification.status === "classified"));
  await source.search(parseState("?category=ai&work_mode=remote"));
  assert.deepEqual(asked, ["data/board/cs.json"]);  // filters reuse the one download
  const all = await source.search(parseState("?status=all"));
  assert.deepEqual(asked, ["data/board/cs.json", "data/board/other.json"]);
  assert.equal(all.meta.total, makeData().jobs.length);
  await source.search(parseState("?status=non_cs"));
  assert.equal(asked.length, 2);
});

test("results match filtering the full data/jobs.json, for every status", async () => {
  const { fetchImpl } = server();
  const split = createBoardSource(fetchImpl, { now: () => NOW });
  const full = createStaticSource(makeData(), { now: () => NOW });
  for (const q of ["", "?status=all", "?status=non_cs", "?status=uncategorized", "?category=ai&sort=oldest",
    "?q=engineer&work_mode=remote", "?visa=yes&visa=conditional"]) {
    const a = await split.search(parseState(q));
    const b = await full.search(parseState(q));
    assert.deepEqual(a.results, b.results, q);
    assert.deepEqual(a.meta, b.meta, q);
    assert.deepEqual(a.facets, b.facets, q);
  }
});

test("a failed download is retried on the next search", async () => {
  let fail = true;
  const { fetchImpl } = server();
  const source = createBoardSource(async (url) => (fail ? new Response("", { status: 503 }) : fetchImpl(url)),
    { now: () => NOW });
  await assert.rejects(source.search(parseState("")), /HTTP 503/);
  fail = false;
  assert.ok((await source.search(parseState(""))).results.length > 0);
});

test("with no API configured the homepage uses the split files, never data/jobs.json", async () => {
  const { asked, fetchImpl } = server();
  const source = chooseSource({ API_BASE: "" }, fetchImpl);
  await source.search(parseState(""));
  assert.deepEqual(asked, ["data/board/cs.json"]);
});
