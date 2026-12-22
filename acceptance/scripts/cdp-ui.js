/* P2 前端验收：通过桌面 Chrome 的 CDP 走三条闭环 + 公开站。 */
const fs = require("fs");
const path = require("path");

const OUT = "/tmp/p2accept/ui";
fs.mkdirSync(OUT, { recursive: true });
const results = [];
const consoleErrors = [];
const failedRequests = [];
let currentUrl = "";

function check(name, ok, detail = "") {
  results.push({ name, ok: !!ok, detail });
  console.log((ok ? "PASS" : "FAIL"), name, ok ? "" : ":: " + JSON.stringify(detail));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function openTab(url) {
  const res = await fetch("http://127.0.0.1:9222/json/new?" + encodeURIComponent(url), {
    method: "PUT",
  });
  const info = await res.json();
  const ws = new WebSocket(info.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = reject;
  });
  let seq = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const item = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) item.reject(new Error(JSON.stringify(msg.error)));
      else item.resolve(msg.result);
      return;
    }
    if (msg.method === "Page.frameNavigated" && msg.params.frame.parentId === undefined) {
      currentUrl = msg.params.frame.url;
    }
    if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      const text = msg.params.args.map((a) => a.value ?? a.description ?? "").join(" ");
      consoleErrors.push({ url: currentUrl, text });
    }
    if (msg.method === "Runtime.exceptionThrown") {
      const d = msg.params.exceptionDetails;
      consoleErrors.push({ url: currentUrl, text: d.text + " " + (d.exception?.description || "") });
    }
    if (msg.method === "Log.entryAdded" && msg.params.entry.level === "error") {
      consoleErrors.push({ url: currentUrl, text: msg.params.entry.text });
    }
    if (msg.method === "Network.responseReceived") {
      const r = msg.params.response;
      if (r.status >= 400) failedRequests.push({ url: r.url, status: r.status });
    }
    if (msg.method === "Network.loadingFailed" && !msg.params.errorText.includes("ERR_ABORTED")) {
      failedRequests.push({ url: currentUrl, error: msg.params.errorText });
    }
  };
  const send = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = ++seq;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });
  await Promise.all([
    send("Page.enable"),
    send("Runtime.enable"),
    send("Log.enable"),
    send("Network.enable"),
  ]);
  return { ws, send };
}

function makeApi(tab) {
  const evaluate = async (expression) => {
    const r = await tab.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error(r.exceptionDetails.text + " " + (r.exceptionDetails.exception?.description || ""));
    }
    return r.result.value;
  };
  const waitFor = async (expression, timeout = 20000) => {
    const started = Date.now();
    let last;
    while (Date.now() - started < timeout) {
      try {
        last = await evaluate(expression);
        if (last) return last;
      } catch (err) {
        last = String(err);
      }
      await sleep(250);
    }
    throw new Error("waitFor timeout: " + expression + " last=" + JSON.stringify(last));
  };
  const nav = async (url) => {
    currentUrl = url;
    await tab.send("Page.navigate", { url });
    await waitFor("document.readyState === 'complete'");
    await sleep(800);
    await evaluate(HELPERS);
  };
  const text = () => evaluate("document.body.innerText");
  const screenshot = async (name) => {
    const shot = await tab.send("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(OUT, name + ".png"), Buffer.from(shot.data, "base64"));
  };
  return { evaluate, waitFor, nav, text, screenshot };
}

const HELPERS = `
window.__norm = (s) => (s || '').replace(/\\s+/g, '');
window.__click = (label, selector) => {
  const target = window.__norm(label);
  const els = [...document.querySelectorAll(selector || 'button, a, .ant-tabs-tab, .ant-table-row')];
  const el = els.find((e) => window.__norm(e.innerText) === target) || els.find((e) => window.__norm(e.innerText).includes(target));
  if (!el) return false;
  el.click();
  return true;
};
window.__field = (label) => {
  const target = window.__norm(label);
  const items = [...document.querySelectorAll('.ant-form-item')];
  const item = items.find((x) => { const l = x.querySelector('label'); return l && window.__norm(l.innerText).startsWith(target); });
  return item ? item.querySelector('input, textarea') : null;
};
window.__set = (el, value) => {
  if (!el) return false;
  const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
  setter.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
};
window.__setLabel = (label, value) => window.__set(window.__field(label), value);
window.__ok = () => {
  const btn = document.querySelector('.ant-modal-footer button.ant-btn-primary, .ant-modal-confirm-btns button.ant-btn-primary');
  if (!btn) return false;
  btn.click();
  return true;
};
window.__layout = () => {
  const root = document.documentElement;
  const ths = [...document.querySelectorAll('th')].map((x) => x.getBoundingClientRect().width);
  return { overflow: root.scrollWidth - window.innerWidth, minTh: ths.length ? Math.min(...ths) : null, ths };
};
`;

async function setup(tab) {
  const api = makeApi(tab);
  await api.evaluate(HELPERS);
  return api;
}

async function main() {
  const tab = await openTab("http://127.0.0.1:3000/login");
  const api = await setup(tab);
  const app = "http://127.0.0.1:3000";
  const stamp = Date.now().toString().slice(-6);

  // 登录
  await api.nav(app + "/login");
  await api.waitFor("document.querySelector('input[autocomplete=username]') !== null");
  await api.evaluate(
    `(() => { const u=document.querySelector('input[autocomplete=username]'); const p=document.querySelector('input[autocomplete=current-password]'); window.__set(u,'admin'); window.__set(p,'accept-password'); return true; })()`,
  );
  await api.evaluate("window.__click('登录')");
  await api.waitFor("location.pathname === '/toolbox'", 20000);
  check("登录成功并跳转工具箱", (await api.evaluate("location.pathname")) === "/toolbox");
  await api.screenshot("01-toolbox");

  // 布局与导航
  const navText = await api.text();
  check(
    "导航包含工作中心/知识库/博客，P2 标记可见",
    navText.includes("工作中心") && navText.includes("知识库") && navText.includes("博客") && navText.includes("P2"),
  );

  // 工作中心闭环
  await api.nav(app + "/work");
  await api.waitFor("document.body.innerText.includes('进行中项目')");
  const workLayout = await api.evaluate("window.__layout()");
  check("工作中心无横向溢出、表头列宽正常", workLayout.overflow <= 2 && (workLayout.minTh === null || workLayout.minTh >= 36), workLayout);
  await api.screenshot("02-work-list");

  await api.evaluate("window.__click('新建项目')");
  await api.waitFor("document.body.innerText.includes('新建项目') && document.querySelector('.ant-modal-footer button.ant-btn-primary') !== null");
  const projectName = `UI验收项目-${stamp}`;
  await api.evaluate(`window.__setLabel('项目名', ${JSON.stringify(projectName)})`);
  await api.evaluate(`window.__setLabel('一句话目标', 'UI 闭环验收')`);
  await api.evaluate("window.__ok()");
  await api.waitFor(`document.body.innerText.includes(${JSON.stringify(projectName)})`, 15000);
  check("新建项目弹窗提交后列表出现新项目", (await api.text()).includes(projectName));
  await api.screenshot("03-work-project-created");

  await api.evaluate(`window.__click(${JSON.stringify(projectName)}, '.ant-table-row a')`);
  await api.waitFor("location.pathname.startsWith('/work/projects/')");
  await api.waitFor("document.body.innerText.includes('进度') && document.body.innerText.includes('关联资料')");
  const detailText = await api.text();
  check(
    "项目详情展示进度/任务/资料/笔记四个页签",
    detailText.includes("概览") && detailText.includes("任务") && detailText.includes("资料") && detailText.includes("笔记") && detailText.includes("关联笔记"),
  );
  await api.screenshot("04-work-project-detail");

  await api.evaluate("[...document.querySelectorAll('.ant-tabs-tab')].find(e => e.innerText.replace(/\\s+/g,'').startsWith('任务')).click()");
  await api.waitFor("document.body.innerText.includes('新建任务')", 10000);
  await api.evaluate("window.__click('新建任务')");
  await api.waitFor("document.querySelector('.ant-modal-footer button.ant-btn-primary') !== null && document.body.innerText.includes('任务标题')");
  const taskTitle = `UI验收任务-${stamp}`;
  await api.evaluate(`window.__setLabel('任务标题', ${JSON.stringify(taskTitle)})`);
  await api.evaluate("window.__ok()");
  await api.waitFor(`document.body.innerText.includes(${JSON.stringify(taskTitle)})`, 15000);
  check("项目详情新建任务成功", (await api.text()).includes(taskTitle));

  await api.evaluate("[...document.querySelectorAll('.ant-tabs-tab')].find(e => e.innerText.replace(/\\s+/g,'').startsWith('概览')).click()");
  await api.waitFor("document.body.innerText.includes('最近工作日志')", 10000);
  await api.evaluate("window.__click('记一条')");
  await api.waitFor("document.body.innerText.includes('今天做了什么') && document.querySelector('.ant-modal-footer button.ant-btn-primary') !== null");
  const logText = `UI验收日志-${stamp}`;
  await api.evaluate(`window.__setLabel('今天做了什么', ${JSON.stringify(logText)})`);
  await api.evaluate("window.__ok()");
  await api.waitFor(`document.body.innerText.includes(${JSON.stringify(logText)})`, 15000);
  check("项目详情记录工作日志成功", (await api.text()).includes(logText));
  await api.screenshot("05-work-task-log");

  // 知识库闭环
  await api.nav(app + "/knowledge");
  await api.waitFor("document.body.innerText.includes('笔记（共')");
  const kbLayout = await api.evaluate("window.__layout()");
  check("知识库列表无横向溢出、表头列宽正常", kbLayout.overflow <= 2 && (kbLayout.minTh === null || kbLayout.minTh >= 36), kbLayout);
  await api.screenshot("06-knowledge-list");

  await api.evaluate("window.__click('新建笔记')");
  await api.waitFor("location.pathname === '/knowledge/new'");
  await api.waitFor("document.querySelector('textarea') !== null");
  // 空标题保存的错误提示
  await api.evaluate("window.__click('保存')");
  await api.waitFor("document.body.innerText.includes('标题不能为空')", 10000);
  check("空标题保存显示前端错误提示", (await api.text()).includes("标题不能为空"));
  await api.screenshot("07-knowledge-empty-error");

  const noteTitle = `UI验收笔记-${stamp}`;
  const noteBody = `# UI 笔记\n\n这是 UI 验收正文，包含 [[UI不存在链接]]。`;
  await api.evaluate(`(() => { window.__setLabel('标题', ${JSON.stringify(noteTitle)}); const ta=document.querySelector('textarea'); window.__set(ta, ${JSON.stringify(noteBody)}); return true; })()`);
  await api.waitFor("document.querySelector('.preview-pane') && document.querySelector('.preview-pane').innerHTML.includes('wikilink')", 15000);
  check("笔记编辑器服务端预览渲染双链（含红链）", (await api.evaluate("document.querySelector('.preview-pane').innerHTML")).includes("wikilink"));
  await api.screenshot("08-knowledge-editor-preview");

  await api.evaluate("window.__click('保存')");
  await api.waitFor("location.pathname.startsWith('/knowledge/') && !location.pathname.endsWith('/new')", 20000);
  await api.waitFor("document.body.innerText.includes('出链') && document.body.innerText.includes('反链')");
  const noteDetail = await api.text();
  check("笔记详情展示出链/反链/引用资料区块", noteDetail.includes("出链") && noteDetail.includes("反链") && noteDetail.includes("引用资料"));
  await api.screenshot("09-knowledge-detail");

  await api.evaluate("window.__click('转为博客草稿')");
  await api.waitFor("location.pathname.startsWith('/blog/')", 20000);
  await api.waitFor("document.body.innerText.includes('编辑文章')");
  check("转为博客草稿后跳转文章编辑器并提示双链", (await api.text()).includes("编辑文章") && (await api.text()).includes("发布前提示"));
  await api.screenshot("10-blog-editor-from-note");

  // 发布 / 下线 / 再发布
  await api.evaluate("window.__click('发布')");
  await api.waitFor("document.body.innerText.includes('已发布')", 20000);
  const pubText = await api.text();
  check("博客发布成功并出现下线按钮与公开链接", pubText.includes("已发布") && pubText.includes("下线") && (await api.evaluate("!![...document.querySelectorAll('a')].find(a=>a.innerText.includes('打开公开页面'))")));
  await api.screenshot("11-blog-published");

  const publicHref = await api.evaluate(
    "([...document.querySelectorAll('a')].find(a=>a.innerText.includes('打开公开页面'))||{}).href || null",
  );
  await api.evaluate("window.__click('下线')");
  await api.waitFor("document.querySelector('.ant-modal-confirm-btns button.ant-btn-primary') !== null");
  await api.evaluate("window.__ok()");
  await api.waitFor("document.body.innerText.includes('已下线')", 20000);
  check("博客下线二次确认后成功", (await api.text()).includes("已下线"));
  await api.screenshot("12-blog-unpublished");

  await api.evaluate("window.__click('发布')");
  await api.waitFor("document.body.innerText.includes('已发布')", 20000);
  check("下线后可重新发布", (await api.text()).includes("已发布"));

  // 博客后台列表
  await api.nav(app + "/blog");
  await api.waitFor("document.body.innerText.includes('已发布') && document.body.innerText.includes('公开域名')");
  const blogList = await api.text();
  check("博客后台统计卡与文章表可用", blogList.includes("草稿") && blogList.includes("公开域名") && blogList.includes(noteTitle));
  await api.screenshot("13-blog-list");

  // 公开站
  const pubTab = await openTab(publicHref || app + "/blog");
  const pubApi = await setup(pubTab);
  await pubApi.nav(publicHref);
  await pubApi.waitFor("document.body.innerText.length > 0");
  const publicText = await pubApi.text();
  check("公开站文章页渲染标题与正文", publicText.includes(noteTitle) && publicText.includes("UI 验收正文"));
  const publicLayout = await pubApi.evaluate("window.__layout()");
  check("公开站无横向溢出", publicLayout.overflow <= 2, publicLayout);
  await pubApi.screenshot("14-public-post");

  await pubApi.nav("http://127.0.0.1:8081/");
  await pubApi.waitFor("document.body.innerText.length > 0");
  check("公开站首页包含已发布文章", (await pubApi.text()).includes(noteTitle));
  await pubApi.screenshot("15-public-index");

  // 工作中心列表复查（预览页）
  await api.nav(app + "/work");
  await api.waitFor("document.body.innerText.includes('进行中项目')");
  check("工作中心列表包含 UI 新建项目", (await api.text()).includes(projectName));
  await api.screenshot("16-work-final");

  // 保留给用户的预览标签页：工作中心、知识库、博客后台、公开站
  const keep = await openTab(app + "/work");
  await setup(keep);
  await makeApi(keep).nav(app + "/work");
  const keep2 = await openTab(app + "/knowledge");
  await setup(keep2);
  await makeApi(keep2).nav(app + "/knowledge");
  const keep3 = await openTab(app + "/blog");
  await setup(keep3);
  await makeApi(keep3).nav(app + "/blog");
  const keep4 = await openTab("http://127.0.0.1:8081/");
  await setup(keep4);
  await makeApi(keep4).nav("http://127.0.0.1:8081/");

  await sleep(1000);
  const filteredConsole = consoleErrors.filter(
    (e) => !/favicon|Failed to load resource: the server responded with a status of 401 \(Unauthorized\)/.test(e.text),
  );
  const filteredFailed = failedRequests.filter(
    (e) => !/favicon|\/api\/v1\/auth\/me$/.test(e.url),
  );
  check("控制台错误为 0", filteredConsole.length === 0, filteredConsole.slice(0, 5));
  check("无失败网络请求", filteredFailed.length === 0, filteredFailed.slice(0, 5));

  const passed = results.filter((r) => r.ok).length;
  console.log(`\n===== UI 小计 =====\n通过 ${passed}/${results.length}，失败 ${results.length - passed}`);
  for (const r of results.filter((x) => !x.ok)) console.log("FAIL", r.name, r.detail);
  fs.writeFileSync(path.join(OUT, "ui-results.json"), JSON.stringify({ results, consoleErrors, failedRequests, publicHref }, null, 2));
  tab.ws.close();
  process.exit(passed === results.length ? 0 : 1);
}

main().catch((err) => {
  console.error("RUNNER ERROR", err);
  fs.writeFileSync(path.join(OUT, "ui-error.txt"), String(err.stack || err));
  process.exit(2);
});
