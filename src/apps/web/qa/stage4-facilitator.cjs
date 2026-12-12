// Offline facilitator: show one frozen anonymous arm and record answers only.
// By default, use the same questions that both readers received.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const readline = require("node:readline/promises");
const { stdin, stdout } = require("node:process");

// Only previously reviewed materials can be used, even when moved to another private directory.
const batches = {
  "2026-12-09-original": {
    dir: "/tmp/fn-stage4-reading",
    hashes: {
      a: "732647cbe128735c1abd5746cf546eba87c5d78ad3de986cab7152bb69d5adcb",
      b: "ac5c0ac5a5aeb6a812a6e99b176b2921f228e5b65eb132d9525826dc7dce60e3",
    },
  },
  "2026-12-12-lineage": {
    dir: path.join(require("node:os").homedir(), ".local/state/fn-reading-1212/lineage"),
    hashes: {
      a: "43c476fe6ec582441c3bf134dbe8e0de978bf4da5cb75593dd9af64cacb1567f",
      b: "86f0fdf99a4899f00cd5dc4060f159c1883265fc6b5c2656f2f9d7836e54072c",
    },
  },
};
const args = process.argv.slice(2);
// Preserve the original documented invocation and its meaning.
const [batch, arm, outputPath] = args.length === 2
  ? ["2026-12-09-original", ...args] : args;
if (![2, 3].includes(args.length) || !Object.hasOwn(batches, batch) || !["a", "b"].includes(arm)) {
  console.error("用法：node stage4-facilitator.cjs <批次> <a|b> <新建记录文件>\n批次：2026-12-09-original、2026-12-12-lineage");
  process.exit(2);
}
const materialPath = path.join(process.env.QA_READING_DIR || batches[batch].dir, `arm-${arm}.txt`);
if (!fs.existsSync(materialPath)) {
  console.error("缺少该批次的原始材料。可用 QA_READING_DIR 指向同一批次的本地副本。");
  process.exit(2);
}
const material = fs.readFileSync(materialPath, "utf8");
const digest = crypto.createHash("sha256").update(material).digest("hex");
if (digest !== batches[batch].hashes[arm]) throw new Error("批次材料哈希不符；未开始记录。");
const questions = [
  "实际更新前后两家公司的排序怎样，为什么？",
  "模拟对照前后排序怎样，为什么？它对真实研究有什么影响？",
  "用户原来哪条持有理由值得复核，材料支持采取什么复核动作、还有哪些信息不足？",
];
const repo = path.resolve(__dirname, "../../../..");
const destination = path.join(fs.realpathSync(path.dirname(outputPath)), path.basename(outputPath));
if (destination === repo || destination.startsWith(repo + path.sep)) {
  throw new Error("记录文件必须位于工作区以外。");
}
// Exclusive creation also prevents replacing either frozen material.
const fd = fs.openSync(destination, "wx", 0o600);
const write = (value) => fs.writeSync(fd, JSON.stringify(value) + "\n");

async function main() {
  const rl = readline.createInterface({ input: stdin, output: stdout });
  try {
    write({ kind: "session", batch, arm, material_sha256: digest });
    console.log(
      `批次 ${batch}，材料 SHA-256 ${digest}。只向本次读者展示 ${arm.toUpperCase()} 组；不要向同一读者展示另一组。`,
    );
    console.log("请勿输入姓名或原始行情；记录开放回答、所指依据及是否求助。");
    console.log("请根据材料回答并指出版本、栏目或短引文。无法判断时，请说明缺什么。");
    // Include the initial reading period in the session duration. Per-question
    // timings below include writing the answer, not just looking for evidence.
    const sessionStart = process.hrtime.bigint();
    console.log(`\n${material}\n`);
    for (const [index, question] of questions.entries()) {
      await rl.question(`\n第 ${index + 1} 题准备好后按 Enter。`);
      const start = process.hrtime.bigint();
      console.log(question);
      const answer = await rl.question("开放回答：");
      const evidence = await rl.question("所指依据：");
      let help;
      do {
        help = (await rl.question("是否求助（y/n）：")).trim().toLowerCase();
      } while (!["y", "n"].includes(help));
      const elapsedSeconds = Number(process.hrtime.bigint() - start) / 1e9;
      write({
        kind: "answer",
        question_number: index + 1,
        question,
        answer,
        evidence,
        elapsed_seconds: Math.round(elapsedSeconds * 100) / 100,
        requested_help: help === "y",
      });
    }
    write({kind: "completed", elapsed_seconds: Number(process.hrtime.bigint() - sessionStart) / 1e9});
    console.log(`记录已保存：${destination}`);
  } finally {
    rl.close();
    fs.closeSync(fd);
  }
}
main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
