// アイコン配布パスの解決と、BFF応答からの image 取り込みのテスト。
// 実行: node --test apps/web/lib/talewiki/image.test.ts
// （既存のWebテスト置き場 tests/bff へ移す場合は import パスだけ直す）
import assert from "node:assert/strict";
import test from "node:test";
import { entityImageSrc, imagePathOf, sanitizeImagePath } from "./image.ts";
import {
  normalizeEntity,
  normalizeSearchResponse,
  normalizeViewResponse,
} from "./bff/client.ts";
import { selectEquipment } from "./planner/data.ts";
import type { Equipment } from "./planner/types.ts";

test("image path keeps plain relative distribution paths only", () => {
  assert.equal(sanitizeImagePath("images/item/herb.png"), "images/item/herb.png");
  assert.equal(
    entityImageSrc("images/item/herb.png"),
    "/UDM/talewiki-data/images/item/herb.png",
  );
  for (const bad of [
    undefined,
    "",
    "https://example.com/x.png",
    "//example.com/x.png",
    "/UDM/talewiki-data/images/item/herb.png",
    "../secret.png",
    "images/../secret.png",
    "images//herb.png",
    "images/herb .png",
  ]) {
    assert.equal(entityImageSrc(bad), undefined, String(bad));
  }
});

test("imagePathOf accepts the string and registry {path} forms", () => {
  assert.equal(imagePathOf("images/skill/chogo.gif"), "images/skill/chogo.gif");
  assert.equal(
    imagePathOf({ path: "images/monster/slime.png", sha256: "abc" }),
    "images/monster/slime.png",
  );
  assert.equal(imagePathOf({ path: "https://example.com/x.png" }), undefined);
  assert.equal(imagePathOf(null), undefined);
  assert.equal(imagePathOf(42), undefined);
});

test("search and entity normalization carry image, absent stays undefined", () => {
  const response = normalizeSearchResponse(
    {
      results: [
        {
          id: "item:herb",
          type: "item",
          slug: "herb",
          title: "薬草",
          categories: [],
          image: "images/item/herb.png",
        },
        {
          id: "item:stone",
          type: "item",
          slug: "stone",
          title: "石",
          categories: [],
        },
        {
          id: "item:evil",
          type: "item",
          slug: "evil",
          title: "悪意",
          categories: [],
          image: "https://example.com/x.png",
        },
      ],
      categories: [],
    },
    "薬草",
  );
  assert.equal(response.results[0].image, "images/item/herb.png");
  assert.equal(response.results[1].image, undefined);
  assert.equal(response.results[2].image, undefined);
  assert.equal(
    normalizeEntity({
      id: "skill:chogo",
      type: "skill",
      slug: "chogo",
      title: "調合スキル",
      image: { path: "images/skill/chogo.gif" },
    })?.image,
    "images/skill/chogo.gif",
  );
});

test("view normalization resolves body entity_ref icons via references and related", () => {
  const view = normalizeViewResponse({
    entity: {
      id: "skill:chogo",
      type: "skill",
      slug: "chogo",
      title: "調合スキル",
      categories: [],
      image: "images/skill/chogo.gif",
    },
    document: {
      schemaVersion: 1,
      sections: [
        {
          heading: "材料",
          blocks: [
            { type: "entity_ref", entityId: "item:herb" },
            { type: "entity_ref", entityIds: ["monster:slime", "item:stone"] },
            {
              type: "paragraph",
              segments: [
                { type: "text", text: "材料は" },
                { type: "entity_ref", entityId: "item:herb", label: "薬草" },
                { type: "text", text: "です。" },
              ],
            },
          ],
        },
      ],
    },
    related: [
      {
        id: "monster:slime",
        type: "monster",
        slug: "slime",
        title: "スライム",
        categories: [],
        image: "images/monster/slime.png",
      },
    ],
    // herb は related に無く、サーバー解決の references から付く。
    // stone はどこにも無く、アイコンなしで題名だけ解決する。
    references: [
      {
        id: "item:herb",
        type: "item",
        slug: "herb",
        title: "薬草",
        categories: [],
        image: "images/item/herb.png",
      },
    ],
    sources: [],
  });
  assert.equal(view.entity.image, "images/skill/chogo.gif");
  const blocks = view.sections[0].blocks;
  assert.equal(blocks[0].kind, "entity");
  if (blocks[0].kind === "entity") {
    assert.equal(blocks[0].entity.title, "薬草");
    assert.equal(blocks[0].entity.image, "images/item/herb.png");
  }
  assert.equal(blocks[1].kind, "list");
  if (blocks[1].kind === "list") {
    const [slime, stone] = blocks[1].items.map((item) => item[0]);
    assert.equal(slime.kind, "entity");
    assert.equal(stone.kind, "entity");
    if (slime.kind === "entity") assert.equal(slime.entity.image, "images/monster/slime.png");
    if (stone.kind === "entity") assert.equal(stone.entity.image, undefined);
  }
  assert.equal(blocks[2].kind, "paragraph");
  if (blocks[2].kind === "paragraph") {
    const inline = blocks[2].inlines[1];
    assert.equal(inline.kind, "entity");
    if (inline.kind === "entity") assert.equal(inline.entity.image, "images/item/herb.png");
  }
});

test("planner selectEquipment carries the master image onto gear", () => {
  const equipment: Equipment = {
    id: "w1",
    name: "試作の剣",
    slot: "weapon",
    level: 310,
    characters: [],
    base: { S: 10, H: 0, I: 0, M: 0 },
    caps: { S: 20, H: 0, I: 0, M: 0 },
    mix: 2,
    bianuFee: null,
    etaFee: null,
    eta: false,
    upgradable: true,
    source: "",
    image: "images/item/sword.png",
  };
  assert.equal(selectEquipment("weapon", equipment).image, "images/item/sword.png");
  assert.equal(
    selectEquipment("weapon", { ...equipment, image: undefined }).image,
    undefined,
  );
});
