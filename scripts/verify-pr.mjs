// Comando de manutenção. Execute apenas em uma cópia confiável e revisada.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const repo = "dinhogehm/peneira";
const workflow = ".github/workflows/testes.yml";
const required = ["testes (3.9)", "testes (3.14)"];

export function verify(pr, runs, head, main, number) {
  assert.equal(pr.number, number);
  assert.equal(pr.state, "OPEN");
  assert.equal(pr.isDraft, false);
  assert.equal(pr.baseRefName, "main");
  assert.equal(pr.baseRefOid, main, "A base mudou");
  assert.equal(pr.headRefOid, head, "O checkout não está no commit do PR");
  assert.equal(pr.headRepositoryOwner.login + "/" + pr.headRepository.name, repo);
  assert.equal(pr.mergeStateStatus, "CLEAN", "O PR possui pendências no GitHub");
  assert.ok(["", "APPROVED"].includes(pr.reviewDecision), "Revisão pendente");

  const checks = pr.statusCheckRollup;
  assert.ok(checks.length > 0);
  for (const check of checks) {
    assert.equal(check.conclusion ?? check.state, "SUCCESS", "Verificação sem sucesso");
  }

  // Vincula os dois jobs ao mesmo fluxo, repositório, PR, base e commit.
  const verified = runs.some(run =>
    run.path === workflow && run.event === "pull_request" &&
    run.head_repository?.full_name === repo && run.head_sha === head &&
    run.status === "completed" && run.conclusion === "success" &&
    run.pull_requests.some(link =>
      link.number === number && link.head.sha === head && link.base.sha === main
    ) && required.every(name => checks.some(check =>
      check.name === name && check.status === "COMPLETED" &&
      check.detailsUrl?.startsWith(run.html_url + "/job/")
    ))
  );
  assert.ok(verified, "Sem confirmação dos dois jobs de testes para este PR e esta base");
}

function main() {
  const { values } = parseArgs({
    options: { pr: { type: "string" }, merge: { type: "boolean", default: false } }
  });
  assert.match(values.pr ?? "", /^[1-9][0-9]*$/, "Informe --pr N");
  const command = (name, ...args) => execFileSync(name, args, { encoding: "utf8" }).trim();
  const git = (...args) => command("git", ...args);
  const gh = (...args) => JSON.parse(command("gh", ...args));
  const api = path => gh("api", "repos/" + repo + "/" + path);
  assert.equal(git("status", "--porcelain"), "", "Há alterações locais");
  assert.equal(gh("repo", "view", "--json", "nameWithOwner").nameWithOwner, repo);
  const head = git("rev-parse", "HEAD");
  const pr = gh("pr", "view", values.pr, "--repo", repo, "--json",
    "number,state,isDraft,baseRefName,baseRefOid,headRefOid,headRepositoryOwner,headRepository," +
    "mergeStateStatus,reviewDecision,statusCheckRollup");
  const runs = api("actions/runs?event=pull_request&head_sha=" + head + "&per_page=100");
  const base = api("commits/main").sha;
  verify(pr, runs.workflow_runs, head, base, Number(values.pr));
  git("merge-base", "--is-ancestor", base, head);
  git("diff", "--check", base + "..." + head);
  console.log("PR #" + values.pr + " verificado em " + head);
  if (values.merge) {
    execFileSync("gh", ["pr", "merge", values.pr, "--repo", repo,
      "--merge", "--match-head-commit", head], { stdio: "inherit" });
  }
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) main();
