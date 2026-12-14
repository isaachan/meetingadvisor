const scenarios = [
  {
    label: '场景 01 · 上线并收到建议',
    steps: [
      {
        type: 'card',
        meta: '会议列表',
        title: '产品发布评审',
        body: '12-08 14:00–15:00 · 会议号 884 201 · 进行中 · 你是组织者',
        actions: [{ label: '上线', primary: true }],
      },
      {
        type: 'card',
        meta: '需要完成授权',
        title: '先完成授权，再继续上线',
        body: '上线需要飞书授权。请在授权页面完成操作，然后点击「检查并继续」。链接 10 分钟内有效。',
        actions: [{ label: '授权飞书' }, { label: '检查并继续' }],
      },
      {
        type: 'text',
        meta: '上线成功',
        title: '会参谋会话已建立',
        body: '「上线」只代表会话建立，尚未连接客户端。请确保会参谋客户端已开启，连接状态可在「当前状态」查看。',
      },
      {
        type: 'card',
        meta: '当前状态',
        title: '会议进行中',
        body: '客户端已连接，会参谋开始结合实时讨论和会议材料。',
        actions: [{ label: '停止会参谋', danger: true }],
      },
      {
        type: 'text',
        meta: '会中建议 · 飞书私聊',
        title: '建议先确认灰度范围，再定发布时间。',
        body: '发布计划已有回滚方案，但还没明确首批用户范围和放量条件。',
      },
    ],
  },
  {
    label: '场景 02 · 申请与审批订阅',
    steps: [
      {
        type: 'card',
        meta: '会议列表 · 非组织者',
        title: '产品发布评审',
        body: '你不是组织者，可以申请订阅本场会议的会中建议。',
        actions: [{ label: '订阅', primary: true }],
      },
      {
        type: 'text',
        meta: '订阅申请已提交',
        title: '等待会议负责人同意',
        body: '批准后才会收到之后的新回答。',
      },
      {
        type: 'card',
        meta: '订阅申请 · 负责人私聊',
        title: '李明申请接收「产品发布评审」的会参谋回答',
        body: '会议号 884 201',
        actions: [{ label: '同意', primary: true }, { label: '拒绝' }],
      },
      {
        type: 'text',
        meta: '订阅结果',
        title: '已批准订阅',
        body: '之后的新回答会发送给对方；不补发历史回答，也不提供完整字幕或录音。',
      },
    ],
  },
  {
    label: '场景 03 · 结束使用',
    steps: [
      {
        type: 'card',
        meta: '会议列表 · 组织者',
        title: '产品发布评审',
        body: '会参谋正在进行中。确认后停止会参谋，但不会退出飞书会议。',
        actions: [{ label: '离开', danger: true }],
      },
      {
        type: 'text',
        meta: '操作结果',
        title: '会参谋已停止',
        body: '「离开」只停止会参谋，你仍在飞书会议中。',
      },
      {
        type: 'card',
        meta: '我的订阅 · 订阅者',
        title: '产品发布评审',
        body: '已订阅，会接收之后的新回答。',
        actions: [{ label: '退订', danger: true }],
      },
      {
        type: 'text',
        meta: '操作结果',
        title: '已取消订阅',
        body: '不再接收新的回答。',
      },
    ],
  },
];

const typeLabels = { card: '交互卡片', text: '纯文本结果' };

const byId = (id) => document.getElementById(id);
const demoButtons = [...document.querySelectorAll('[data-demo]')];
const next = byId('scene-next');
const formatStep = (n) => String(n).padStart(2, '0');
let sceneIndex = 0;
let stepIndex = 0;

function renderDemo() {
  const { label, steps } = scenarios[sceneIndex];
  const step = steps[stepIndex];
  byId('scene-label').textContent = label;
  const type = byId('scene-type');
  type.textContent = typeLabels[step.type];
  type.className = `tag ${step.type}`;
  byId('scene-meta').textContent = step.meta;
  byId('scene-title').textContent = step.title;
  byId('scene-body').textContent = step.body;
  const actions = byId('scene-buttons');
  const buttons = step.actions || [];
  actions.replaceChildren(...buttons.map(({ label: text, primary, danger }) => {
    const button = document.createElement('span');
    button.className = 'mock-btn' + (primary ? ' primary' : '') + (danger ? ' danger' : '');
    button.textContent = text;
    return button;
  }));
  actions.hidden = buttons.length === 0;
  byId('scene-count').textContent = `${formatStep(stepIndex + 1)} / ${formatStep(steps.length)}`;
  next.textContent = stepIndex === steps.length - 1 ? '重新演示 ↻' : '下一步 →';
  demoButtons.forEach((button) => {
    button.setAttribute('aria-pressed', String(Number(button.dataset.demo) === sceneIndex));
  });
}

demoButtons.forEach((button) => button.addEventListener('click', () => {
  sceneIndex = Number(button.dataset.demo);
  stepIndex = 0;
  renderDemo();
}));

next.addEventListener('click', () => {
  stepIndex = (stepIndex + 1) % scenarios[sceneIndex].steps.length;
  renderDemo();
});

const statFields = [
  ['meetings', 'stat-meetings'],
  ['minutes', 'stat-minutes'],
  ['suggestions', 'stat-suggestions'],
];
const RELEASE_PAGE = 'https://github.com/isaachan/meetingadvisor-client/releases/latest';
const RELEASE_ASSET_PREFIX = 'https://github.com/isaachan/meetingadvisor-client/releases/download/';
const releaseTargets = [
  ['macos-arm64', 'download-macos', 'macos-release'],
  ['macos12-arm64', 'download-macos12', 'macos12-release'],
  ['windows-x64', 'download-windows', 'windows-release'],
];

function renderAsOf(id, generatedAt) {
  const generated = new Date(generatedAt);
  if (Number.isNaN(generated.getTime())) return;
  const label = new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(generated);
  byId(id).textContent = `数据截至 ${label}`;
}

function renderStats(data) {
  if (data.schema !== 1) return false;
  const valid = statFields.every(([key]) => Number.isInteger(data[key]) && data[key] >= 0);
  if (!valid || typeof data.generated_at !== 'string') return false;
  statFields.forEach(([key, id]) => {
    byId(id).textContent = new Intl.NumberFormat('zh-CN').format(data[key]);
  });
  renderAsOf('stats-as-of', data.generated_at);
  return true;
}

async function loadStats() {
  try {
    const response = await fetch('./stats/stats.json', { cache: 'no-store' });
    if (!response.ok) return;
    renderStats(await response.json());
  } catch {
    // Keep the em dashes and the "暂未公开" label.
  }
}

function renderRelease(data) {
  const release = data.release;
  if (!release || typeof release !== 'object' || Array.isArray(release)) return false;
  if (typeof release.version !== 'string' || !/^\d+\.\d+\.\d+$/.test(release.version)) return false;
  if (!release.assets || typeof release.assets !== 'object' || Array.isArray(release.assets)) return false;
  releaseTargets.forEach(([key, linkId, statusId]) => {
    const link = byId(linkId);
    const status = byId(statusId);
    const asset = release.assets[key];
    if (asset && typeof asset.url === 'string' && asset.url.startsWith(RELEASE_ASSET_PREFIX)) {
      link.href = asset.url;
      status.textContent = `最新版 v${release.version}`;
    } else {
      link.href = RELEASE_PAGE;
      status.textContent = '暂不可用，前往 GitHub 查看';
    }
  });
  return true;
}

function renderDownloads(data) {
  if (data.schema !== 1) return false;
  if (!Number.isInteger(data.downloads) || data.downloads < 0) return false;
  if (typeof data.generated_at !== 'string') return false;
  byId('stat-downloads').textContent = new Intl.NumberFormat('zh-CN').format(data.downloads);
  renderAsOf('downloads-as-of', data.generated_at);
  return true;
}

async function loadDownloads() {
  try {
    const response = await fetch('./stats/downloads.json', { cache: 'no-store' });
    if (!response.ok) return;
    const data = await response.json();
    renderDownloads(data);
    renderRelease(data);
  } catch {
    // Keep the em dash and the "暂未公开" label.
  }
}

loadStats();
loadDownloads();

const navLinks = [...document.querySelectorAll('.navlinks a')];
const navSections = navLinks.map((link) => byId(link.hash.slice(1)));
const header = document.querySelector('.top');
const download = byId('download');

function syncNav() {
  const marker = header.getBoundingClientRect().bottom + 32;
  const active = download.getBoundingClientRect().top > marker
    ? navSections.findLastIndex((section) => section.getBoundingClientRect().top <= marker)
    : -1;
  navLinks.forEach((link, index) => {
    if (index === active) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  });
}

window.addEventListener('scroll', syncNav, { passive: true });
window.addEventListener('resize', syncNav);
syncNav();
