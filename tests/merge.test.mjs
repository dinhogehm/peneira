import assert from "node:assert/strict";
import test from "node:test";
import { verify } from "../scripts/verify-pr.mjs";

function fixture() {
  const url = "https://github.com/dinhogehm/peneira/actions/runs/123";
  const pr = {
    number: 1, state: "OPEN", isDraft: false, baseRefName: "main", baseRefOid: "base",
    headRepositoryOwner: {login:"dinhogehm"}, headRepository: {name:"peneira"},
    headRefOid: "head", mergeStateStatus: "CLEAN", reviewDecision: "",
    statusCheckRollup: ["3.9", "3.14"].map((v, i) => ({
      name: "testes (" + v + ")", status: "COMPLETED", conclusion: "SUCCESS",
      detailsUrl: url + "/job/" + i
    }))
  };
  const run = {
    path: ".github/workflows/testes.yml", event: "pull_request", status: "completed",
    conclusion: "success", head_repository: {full_name:"dinhogehm/peneira"},
    head_sha: "head", html_url: url,
    pull_requests: [{number: 1, head: {sha:"head"}, base: {sha:"base"}}]
  };
  return {pr, run};
}

test("aceita os dois jobs do mesmo PR e commit", () => {
  const {pr, run} = fixture();
  verify(pr, [run], "head", "base", 1);
});

for (const [key, value] of Object.entries({
  isDraft: true, state: "CLOSED", headRefOid: "outro", baseRefName: "develop",
  baseRefOid: "anterior", reviewDecision: "CHANGES_REQUESTED", mergeStateStatus: "BLOCKED",
  statusCheckRollup: [], headRepositoryOwner: {login:"fork"}
})) {
  test("recusa PR com " + key + " incorreto", () => {
    const {pr, run} = fixture();
    assert.throws(() => verify({...pr, [key]: value}, [run], "head", "base", 1));
  });
}

test("recusa CI alheia, incompleta ou com falhas", () => {
  const {pr, run} = fixture();
  for (const patch of [{head_sha:"outro"}, {event:"push"}, {pull_requests:[]},
                        {html_url:"outra"}, {path:"outro"}, {conclusion:"failure"}]) {
    assert.throws(() => verify(pr, [{...run, ...patch}], "head", "base", 1));
  }
  pr.statusCheckRollup.pop();
  assert.throws(() => verify(pr, [run], "head", "base", 1));
  pr.statusCheckRollup.push({...fixture().pr.statusCheckRollup[1], conclusion:"FAILURE"});
  assert.throws(() => verify(pr, [run], "head", "base", 1));
});
