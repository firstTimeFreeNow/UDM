import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import type { TalewikiAskRequest, TalewikiAskEvent } from "@udm/contracts/talewiki";
import { toAskEvent, askTalewiki } from "../../apps/web/lib/talewiki/bff/client.ts";

test("calculation additions remain optional on the existing ask route", () => {
  const schema=JSON.parse(readFileSync("packages/contracts/openapi.json","utf8"));
  const models=schema.components.schemas;
  assert.deepEqual(models.TalewikiAskRequest.required,["question"]);
  assert.deepEqual(models.TalewikiAskEvent.required,["type"]);
  assert.equal(models.TalewikiAskRequest.properties.continuationToken.maxLength,16384);
  assert.equal(models.TalewikiAskEvent.properties.calculation.$ref,"#/components/schemas/TalewikiCalculation");
  const legacy:TalewikiAskRequest={question:"調合について"};
  const done:TalewikiAskEvent={type:"done"};
  assert.ok(legacy.question && done.type);
});
test("structured results and continuation tokens pass through SSE normalization", () => {
  const calculation:NonNullable<TalewikiAskEvent["calculation"]>={status:"ok",rule_id:"rule",version:"v",sha256:"a".repeat(64),outputs:{expected_trials:"10.00"},reasons:[]};
  const event=toAskEvent("message",{type:"done",calculation,continuationToken:"opaque"});
  assert.deepEqual(event?.calculation,calculation);
  assert.equal(event?.continuationToken,"opaque");
  const blocked=toAskEvent("message",{type:"done",calculation:{...calculation,status:"blocked"}});
  assert.equal(blocked?.calculation,undefined,"never expose numerical outputs of a failed calculation");
  assert.equal(toAskEvent("message",{type:"missing_inputs",missingInputs:[],continuationToken:"opaque"})?.continuationToken,"opaque");
});
test("form values and opaque token are sent without adding a route or auth flow", async t => {
  const old=process.env.NEXT_PUBLIC_UDM_API_URL;
  process.env.NEXT_PUBLIC_UDM_API_URL="https://bff.fixture.example";
  t.after(()=>{if(old===undefined)delete process.env.NEXT_PUBLIC_UDM_API_URL;else process.env.NEXT_PUBLIC_UDM_API_URL=old;});
  await askTalewiki({question:"確率",history:[],inputs:{trial_count:2},continuationToken:"opaque"},async()=>"fixture-auth",()=>{}, {
    fetchImpl:async(url,init)=>{
      assert.equal(String(url),"https://bff.fixture.example/v1/talewiki/ask");
      assert.deepEqual(JSON.parse(String(init?.body)),{question:"確率",history:[],inputs:{trial_count:2},continuationToken:"opaque"});
      assert.equal((init?.headers as Record<string,string>).Authorization,"Bearer fixture-auth");
      return new Response('data: {"type":"done"}\n\n');
    },
  });
});
