# 法官端 Android 化实施计划(FastAPI 版)

> **范围**:把 `D:\Wolfkilling-FastAPI` 的法官端打包成 Android APK,装在 **iQOO Pad 2** 上当法官设备。玩家端继续走网页(浏览器扫码加入),不做玩家端 APK。
>
> **TL;DR**:Capacitor 8 套壳 + 横屏锁定 + WebView 后端地址注入,3-4 天完工。WebSocket 和状态机都现成,后端 0 改动。

---

## 1. 目标与不目标

### ✅ 目标
1. 法官设备(iQOO Pad 2)安装 1 个 APK,打开即进法官台
2. APK 内嵌 `templates/judge.html` + `static/judge.js` + `static/style.css` + `static/endgame.css`(WebView 加载本地资源,启动快、离线可缓存)
3. APK 通过 WebView 调用同设备的 FastAPI 后端(`http://127.0.0.1:8000` 或局域网 IP)
4. 横屏锁定,触摸目标 ≥ 48dp,大字号适配 10.4 寸平板
5. 平板同设备三合一:开 WiFi 热点 + Termux 跑 FastAPI + APK 法官台

### ❌ 不目标(v2/v3 再做)
- 玩家端 APK(本计划范围内不做)
- 系统级推送(LocalNotifications / FCM),因为玩家端没装 APK
- 法官端离线模式(法官端是控制台,断网没意义)
- HTTP/2 优化(收益小,实测后再决定)

---

## 2. 工作区与依赖

### 2.1 工作区
**全部工作在 `D:\Wolfkilling-FastAPI\` 下**,不污染 Flask 老版。

### 2.2 工具链(都已就绪)
- Node 24.18 + npm 11.16 ✅
- Java 20 ✅
- Android Studio(2026-08-10 装好)✅
- iQOO Pad 2(目标设备,装 Termux)⏳

### 2.3 需要新增
- `@capacitor/core@8` `@capacitor/cli@8` `@capacitor/android@8`(3 个 npm 包,共 ~50MB)
- Android keystore(自签,文件名 `wolfkilling.keystore`,妥善保管,丢了重签后用户必须重装 APK)

### 2.4 平板侧
- 装 **Termux**(从 F-Droid,**不要 Google Play**,因 Play 版已停维护)
- Termux 内 `pkg install python` + `pip install -r requirements.txt`

---

## 3. 现状盘点(2026-08-20)

| 项 | 状态 | 说明 |
|---|---|---|
| FastAPI 后端 | ✅ 完整 | `main.py` + `app/core/state.py` 状态机 |
| WebSocket | ✅ 完整 | `app/ws/manager.py` + `app/ws/endpoints.py`,原生 FastAPI WS |
| 玩家端(网页) | ✅ 完整 | `templates/player.html` + `static/player.js`,本计划不动 |
| 法官端(网页) | ✅ 完整 | `templates/judge.html` + `static/judge.js`,**APK 入口** |
| Capacitor 工程 | ❌ 不存在 | 要从 0 搭 |
| `android/` 目录 | ❌ 不存在 | 要从 0 搭 |
| `capacitor.config.json` | ❌ 不存在 | 要从 0 搭 |

**好消息**:`templates/judge.html` 是纯静态 HTML(无 Jinja 变量,所有 `?key=` 都从 URL/localStorage 拿),同步脚本可以 1:1 复制,**几乎零处理**。

**关键改造点**:`static/judge.js` 里:
- `api('/api/...')` 用相对路径(第 37-47 行)→ WebView 下会指向 `http://localhost:8000/api/...`,**需要注入后端地址**
- `connectWs()` 用 `location.host`(第 101-102 行)→ WebView 下 location.host 是空字符串或 `localhost`,**需要注入后端地址**

---

## 4. 关键架构决策

### 4.1 后端地址注入(最关键)

**问题**:WebView 加载 `file:///android_asset/public/index.html` 时:
- 相对 URL `/api/foo` → `http://localhost:8000/api/foo`(不是真后端)
- `location.host` → 空字符串
- 绝对 URL 写死 → 失去灵活性(平板 IP 会变)

**方案:非侵入式 monkey patch**(✅ 选定)

**新建文件 `judge_web/app-init.js`**,在 `judge_web/index.html` 顶部 `<script>` 标签里先于 `judge.js` 加载:

```js
// 1. 从 localStorage 读后端地址(法官首次启动时输入并存)
const SERVER_KEY = 'wolfkilling_server_url';
let serverUrl = localStorage.getItem(SERVER_KEY);

if (!serverUrl) {
  // 弹输入框(或跳转到一个简洁的设置页)
  serverUrl = prompt('请输入后端地址(如 http://192.168.43.1:8000)', 'http://192.168.43.1:8000');
  if (!serverUrl) throw new Error('未配置后端地址');
  localStorage.setItem(SERVER_KEY, serverUrl.replace(/\/+$/, ''));
}

// 2. Monkey patch fetch:相对路径 → 拼上 serverUrl
const origFetch = window.fetch;
window.fetch = function(input, init) {
  if (typeof input === 'string' && input.startsWith('/')) {
    input = serverUrl + input;
  } else if (input instanceof Request && input.url.startsWith('/')) {
    input = new Request(serverUrl + input.url, input);
  }
  return origFetch.call(this, input, init);
};

// 3. Monkey patch WebSocket:相对路径 / 裸 host → 拼上 serverUrl
const OrigWS = window.WebSocket;
window.WebSocket = function(url, protocols) {
  if (typeof url === 'string') {
    if (url.startsWith('/')) {
      const proto = serverUrl.startsWith('https') ? 'wss' : 'ws';
      url = proto + '://' + serverUrl.replace(/^https?:\/\//, '') + url;
    } else if (url.startsWith('ws://') || url.startsWith('wss://')) {
      // 已经是绝对 ws,检查 host 是不是空,如果是空就替换
      const u = new URL(url);
      if (!u.host || u.host === 'localhost' || u.host === '127.0.0.1') {
        const proto = serverUrl.startsWith('https') ? 'wss' : 'ws';
        const tail = u.pathname + u.search;
        url = proto + '://' + serverUrl.replace(/^https?:\/\//, '') + tail;
      }
    }
  }
  return new OrigWS(url, protocols);
};
// 保留原型链
window.WebSocket.prototype = OrigWS.prototype;
```

**收益**:
- `static/judge.js` **零改动**,主源代码完全保持
- 同步脚本更简单,judge.html/js 1:1 复制即可
- 切换后端地址(平板 IP 变了)只需要清 localStorage 或在设置页改

**注意**:
- prompt() 在 WebView 里**可能**被拦截,需要测试;如不行改成"在 judge.html 顶部放一个红色横幅 + 设置按钮,点进去到设置页",设置页是纯 HTML 表单
- 真实实现可以用 Capacitor 的 `App.addListener('appStateChange')` 检测从后台恢复时检查 localStorage,如果被清了就重弹

### 4.2 同步脚本(sync_judge.py)

**新建文件 `sync_judge.py`**,职责:把 `templates/judge.html` + `static/*` 复制到 `judge_web/`,并在 HTML 里把 `/static/...` 改成相对路径 + 注入 `app-init.js`。

```python
#!/usr/bin/env python3
"""同步 judge 端到 Capacitor web 目录 + 注入 app-init.js + 改绝对路径为相对"""
import shutil
from pathlib import Path

ROOT = Path(__file__).parent
SRC_TPL = ROOT / "templates" / "judge.html"
SRC_STATIC = ROOT / "static"
DST = ROOT / "judge_web"
DST.mkdir(exist_ok=True)

# 1. 复制静态资源
shutil.copy(SRC_STATIC / "judge.js", DST / "judge.js")
shutil.copy(SRC_STATIC / "style.css", DST / "style.css")
shutil.copy(SRC_STATIC / "endgame.css", DST / "endgame.css")

# 2. 复制并改造 judge.html
html = SRC_TPL.read_text(encoding="utf-8")
# /static/... → ./xxx(去掉绝对路径,改相对)
html = html.replace('href="/static/', 'href="./')
html = html.replace('src="/static/', 'src="./')

# 3. 注入 app-init.js(在原 judge.js 之前)
html = html.replace(
    '<script src="./judge.js"></script>',
    '<script src="./app-init.js"></script>\n  <script src="./judge.js"></script>'
)

# 4. 改名为 index.html(Capacitor 默认入口)
(DST / "index.html").write_text(html, encoding="utf-8")
print(f"✅ Synced to {DST}")
```

**核心点**:
- `/static/judge.js` → `./judge.js`(WebView 必须用相对路径)
- `app-init.js` 在 `judge.js` 之前加载(否则 monkey patch 漏掉第一个 fetch)
- 复制 `endgame.css` 因为 judge.html 引用了

### 4.3 AndroidManifest 关键字段

`android/app/src/main/AndroidManifest.xml`:

```xml
<activity
    android:name=".MainActivity"
    android:exported="true"
    android:configChanges="orientation|keyboardHidden|keyboard|screenSize|locale|smallestScreenSize|screenLayout|uiMode|navigation"
    android:label="@string/title_activity_main"
    android:theme="@style/AppTheme.NoActionBarLaunch"
    android:launchMode="singleTask"
    android:screenOrientation="sensorLandscape"   <!-- 关键:横屏锁定,允许左右翻转 -->
    android:hardwareAccelerated="true">
    
    <intent-filter>
        <action android:name="android.intent.action.MAIN" />
        <category android:name="android.intent.category.LAUNCHER" />
    </intent-filter>
</activity>
```

**关键**:
- `screenOrientation="sensorLandscape"`:锁定横屏但允许 180° 翻转(平板可能正反拿)
- `configChanges` 包含 `orientation` 之类:横竖屏切换不重建 Activity(避免 state 清空 + WS 断)
- `launchMode="singleTask"`:从后台恢复不重建

### 4.4 沉浸式全屏

`android/app/src/main/java/com/wolfkilling/judge/MainActivity.java`,在 `onCreate` 加:

```java
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;

@Override
public void onCreate(Bundle savedInstanceState) {
    super.onCreate(savedInstanceState);
    
    // 沉浸式:隐藏状态栏 + 导航栏,边缘滑动显示
    WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
    WindowInsetsControllerCompat controller = new WindowInsetsControllerCompat(getWindow(), getWindow().getDecorView());
    controller.hide(WindowInsetsCompat.Type.systemBars());
    controller.setSystemBarsBehavior(WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
}
```

**收益**:屏幕全部给法官 UI 用,系统栏需要时边缘滑动呼出。

---

## 5. 详细实施步骤

### Step 1:Capacitor 工程脚手架(0.5 天)

```powershell
cd D:\Wolfkilling-FastAPI

# 1. 初始化 npm(已有可跳)
npm init -y

# 2. 装 Capacitor 8
npm i -D @capacitor/core@8 @capacitor/cli@8 @capacitor/android@8

# 3. 初始化 Capacitor(注意:在 D:\Wolfkilling-FastAPI 根目录)
npx cap init "Wolfkilling Judge" com.wolfkilling.judge --web-dir=judge_web

# 4. 创建 web 目录(空,后面用 sync_judge.py 填)
mkdir judge_web
New-Item judge_web/.gitkeep

# 5. 添加 Android 平台
npx cap add android

# 6. 第一次同步
npx cap sync android
```

**产出**:
- `capacitor.config.json`
- `package.json`(devDependencies 加上 3 个 @capacitor/*)
- `android/` 目录(完整 Gradle 工程)
- `.gitignore` 加 `node_modules/` `android/app/build/` `android/build/`

**验收**:`npx cap doctor` 全绿。

### Step 2:sync_judge.py 同步脚本(0.5 小时)

按 §4.2 写 `sync_judge.py`,跑一次:

```powershell
python sync_judge.py
# 输出:✅ Synced to D:\Wolfkilling-FastAPI\judge_web
```

**验收**:
- `judge_web/index.html` 存在,内容是改完的 judge.html
- `judge_web/judge.js` `style.css` `endgame.css` 存在
- `judge_web/index.html` 里 `/static/` 已全部变成 `./`
- 顶部 `<script src="./app-init.js">` 在 `<script src="./judge.js">` 之前

**为什么这步单列**:以后每次改 `static/judge.js` 都要重跑这个脚本。后续接 npm scripts 自动化。

### Step 3:app-init.js 后端地址注入(0.5 小时)

按 §4.1 写 `judge_web/app-init.js`,在 `judge_web/` 下手写(因为这是 APK 专用,不属于主源代码)。

**测试**:
- 浏览器打开 `judge_web/index.html`(起个临时 http server:`python -m http.server 8001 --directory judge_web`)
- 应该弹 prompt 输地址
- 输入 `http://192.168.x.1:8000` 后,Network 面板看 fetch 走的就是这个地址
- WS 同样验证

**风险**:`prompt()` 在某些 WebView 下可能被静默拦截,要做 fallback:
```js
if (!serverUrl) {
  // fallback:跳到内嵌的设置页
  document.body.innerHTML = `
    <div style="padding:40px;font-size:24px">
      <h1>请先配置后端地址</h1>
      <p>请打开法官端网页版,把地址复制到这里。</p>
      <input id="srv" style="font-size:24px;padding:12px;width:80%" 
             placeholder="http://192.168.43.1:8000">
      <button onclick="save()" style="font-size:24px;padding:12px 24px;margin-left:12px">
        保存并刷新
      </button>
    </div>
    <script>
      function save() {
        const v = document.getElementById('srv').value.trim();
        if (v) {
          localStorage.setItem('${SERVER_KEY}', v.replace(/\\/+$/, ''));
          location.reload();
        }
      }
    <\/script>
  `;
  throw new Error('未配置');
}
```

### Step 4:平板 UI 适配 CSS(1 天)

**新建文件 `static/judge-tablet.css`**(在主源代码下,因为这个 CSS 也可能用于未来浏览器端平板适配,APK 同步时和 style.css 一起拷):

```css
/* iQOO Pad 2 (10.4 寸, 3200×2136, 横屏) 专属 */
@media (min-width: 1024px) and (orientation: landscape) {
  body.judge { font-size: 18px; }
  
  .judge-header { 
    padding: 16px 24px;
    font-size: 20px;
  }
  
  /* 座位网格:横屏 4×3 排列(4 列 3 行) */
  /* (具体看你 judge.html 里座位网格的 class 名) */
  
  /* 触摸目标:按钮最小 48dp */
  button { 
    min-height: 48px; 
    padding: 12px 20px;
    font-size: 18px;
  }
  
  /* 倒计时大字号 */
  .countdown { 
    font-size: 64px; 
    font-weight: 700;
  }
  
  /* 投票面板右侧 drawer */
  #setupModal { 
    left: auto; 
    right: 0; 
    top: 0; 
    bottom: 0; 
    width: 480px; 
    max-width: 80vw;
  }
}
```

**`templates/judge.html` 顶部** 引入:
```html
<link rel="stylesheet" href="./style.css">
<link rel="stylesheet" href="./endgame.css">
<link rel="stylesheet" href="./judge-tablet.css">  <!-- 新增 -->
```

**sync_judge.py** 同步时把这行加进去(或在脚本里统一追加 `<link rel="stylesheet" href="./judge-tablet.css">`)。

**关键细节**:
- 实际改 CSS 前,先看 `static/style.css` 里座位网格的 class 名,在 tablet.css 里精准覆盖
- 触摸目标 ≥ 48dp 是 Material Design 硬性要求,法官走动时按错代价大
- 横屏布局要"扫一眼就能看到全部状态",所以重要信息(阶段名、倒计时、当前轮次)放顶部固定栏,座位放中央大区域,操作按钮放底部

**验收**:
- 浏览器调 1024×768 landscape,UI 走大屏布局
- 座位网格 4×3 排开
- 倒计时字号 ≥ 48px
- 所有按钮可点区域 ≥ 48dp(用 Chrome DevTools 测量)

### Step 5:AndroidManifest + 沉浸式(0.5 小时)

按 §4.3 + §4.4 改 `android/app/src/main/AndroidManifest.xml` + `MainActivity.java`。

**风险**:`android:configChanges` 列表要全,否则横竖屏切换会重建 Activity(WS 断)。

### Step 6:签名 + 装机(0.5 天)

```powershell
# 1. 生成 keystore(只做一次)
keytool -genkey -v -keystore android/app/wolfkilling.keystore -alias wolfkilling -keyalg RSA -keysize 2048 -validity 10000
# 会问密码 + 姓名城市,密码记牢,丢了重签老用户必须卸载重装

# 2. 配 signingConfigs(android/app/build.gradle)
# release {
#   signingConfig signingConfigs.release
# }
# signingConfigs {
#   release {
#     storeFile file('wolfkilling.keystore')
#     storePassword 'YOUR_PASSWORD'
#     keyAlias 'wolfkilling'
#     keyPassword 'YOUR_PASSWORD'
#   }
# }

# 3. Build APK
cd android
.\gradlew assembleRelease
# 产出:app/build/outputs/apk/release/app-release.apk

# 4. 推到平板
adb install -r app/build/outputs/apk/release/app-release.apk

# 或拷到 U 盘 / 用 AirDroid 推
```

**验收**:
- 平板装上后桌面有"狼人杀法官"图标
- 点击进入,横屏锁定,顶部状态栏隐藏
- 弹 prompt 输后端地址,输入 `http://127.0.0.1:8000`(平板同设备)
- 法官台 UI 出现,座位网格 4×3

### Step 7:Termux 一键脚本 + 整合(0.5 天)

**本地新增 `start-wolfkilling.sh`**(项目根目录,文档用):

```bash
#!/data/data/com.termux/files/usr/bin/bash
# 狼人杀法官一键启动(Termux 端)
# 用法:放到 ~/start-wolfkilling.sh,chmod +x,./start-wolfkilling.sh

set -e
echo "[start] 进入项目目录..."
cd ~/wolfkilling-fastapi || { echo "❌ 项目目录不存在,先 git clone"; exit 1; }

echo "[start] 防杀进程..."
termux-wake-lock

echo "[start] 拉最新代码(可选,需要联网)..."
git pull origin master || echo "⚠️  git pull 失败,继续"

echo "[start] 启动 FastAPI 服务(uvicorn, 监听 0.0.0.0:8000)..."
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

**部署步骤**(在平板 Termux 里):
```bash
pkg update && pkg upgrade
pkg install python git
pip install -r requirements.txt  # 或安装 uvicorn fastapi websockets orjson

# 把 start-wolfkilling.sh 放进去
chmod +x ~/start-wolfkilling.sh

# 启动
./start-wolfkilling.sh
```

**关键设置**:
- Termux 设置 → 通知 → 设为前台服务
- 设置 → 电池 → 后台省电 → 排除 Termux
- 设置 → 应用管理 → Termux → 自启动 → 允许

**整合测试**:
- 平板:开 WiFi 热点(默认 `192.168.x.1`)+ Termux 跑服务 + 装 APK 法官
- 玩家手机:连平板热点,浏览器开 `http://192.168.x.1:8000/`,扫码加入
- 跑一局完整 12 人

---

## 6. 文件改动总览

### 新增(项目根)
| 文件 | 大小 | 用途 |
|---|---|---|
| `judge_web/index.html` | ~3KB | sync 后的入口(在 .gitignore) |
| `judge_web/judge.js` | ~40KB | sync 自 static/(在 .gitignore) |
| `judge_web/style.css` | ~5KB | sync 自 static/(在 .gitignore) |
| `judge_web/endgame.css` | ~2KB | sync 自 static/(在 .gitignore) |
| `judge_web/app-init.js` | ~2KB | APK 专用,后端地址注入(在 .gitignore) |
| `sync_judge.py` | ~30 行 | 同步脚本(在 git 里) |
| `start-wolfkilling.sh` | ~20 行 | Termux 启动脚本(在 git 里) |
| `JUDGE_APK_PLAN.md` | 本文件 | 计划文档(在 git 里) |

### 新增(主源代码)
| 文件 | 大小 | 用途 |
|---|---|---|
| `static/judge-tablet.css` | ~2KB | 平板横屏专属 CSS(在 git 里) |

### Capacitor 生成(基本全在 .gitignore)
| 路径 | 用途 |
|---|---|
| `capacitor.config.json` | Capacitor 配置(在 git 里) |
| `package.json` | 加 3 个 devDependencies(在 git 里) |
| `android/` | 完整 Android 工程(**在 git 里**,这是有价值的工程) |
| `node_modules/` | npm 依赖(在 .gitignore) |

### 修改
| 文件 | 改动 |
|---|---|
| `templates/judge.html` | 顶部 `<link>` 加一行 `judge-tablet.css` |
| `static/judge.js` | **零改动** ✅ |
| `templates/player.html` | **零改动** ✅(玩家端不做 APK) |
| FastAPI 后端 | **零改动** ✅ |

---

## 7. 风险与应对

| # | 风险 | 概率 | 影响 | 应对 |
|---|---|---|---|---|
| 1 | WebView 拦截 fetch / WebSocket 行为不一致 | 中 | 致命 | app-init.js 里 fetch + WebSocket 双 monkey patch,断网时 prompt 重输 |
| 2 | Android 后台杀进程(法官也要白名单) | 高 | 中 | 安装时弹提示页引导用户设自启动;APK 内首启检测 + Toast 提示 |
| 3 | 平板热点 + 服务同设备,性能不够 | 低 | 中 | 12 人长轮询已实测 0~5ms,iQOO Pad 2 完全够;但要压测 |
| 4 | 平板 IP 变(开热点重连) | 高 | 中 | app-init.js 检测后端连不上 → 弹重输地址;或加一个"重置地址"按钮 |
| 5 | Capacitor 8 与 Gradle 8 / Java 20 兼容性 | 低 | 中 | npx cap doctor 报错就降级 Java 17(8.x Capacitor 推荐) |
| 6 | 自签 keystore 丢失 | 中 | 中(用户要重装) | README 写明:keystore 在 `android/app/`,备份到云盘 |
| 7 | 横屏布局在 7 寸手机(法官误用)挤爆 | 中 | 低 | tablet.css 用 @media 限定 min-width:1024px,小屏走原桌面布局(可能丑但能用) |
| 8 | judge.html 后续改动后忘了 sync | 高 | 中 | 加 npm script:`"sync:judge": "python sync_judge.py"`,改动后必须 `npm run sync:judge` |

---

## 8. 工作量与里程碑

| 步骤 | 工作量 | 里程碑 | 验证 |
|---|---|---|---|
| Step 1 脚手架 | 0.5 天 | `npx cap doctor` 全绿 | Android Studio 能打开 |
| Step 2 同步脚本 | 0.5 小时 | `judge_web/index.html` 存在 + 路径已改 | 双击能在浏览器开 |
| Step 3 app-init | 0.5 小时 | 临时 HTTP server 跑通 fetch 拦截 | DevTools 看 fetch 走的是 serverUrl |
| Step 4 平板 CSS | 1 天 | 浏览器 1024×768 调 OK | 触摸目标 + 倒计时 + 网格全 OK |
| Step 5 Manifest | 0.5 小时 | AndroidManifest + MainActivity 改完 | Android Studio 编译通过 |
| Step 6 签名装机 | 0.5 天 | APK 装上平板,首启能进法官台 | 横屏 + 隐藏栏 + 后端连得上 |
| Step 7 Termux + 整合 | 0.5 天 | 平板三合一跑通 | 12 人一局完整,锁屏/恢复不卡 |
| **合计** | **3-4 天** | | |

---

## 9. 验收清单(整合测试)

### 9.1 启动
- [ ] 平板开 Termux + 跑 `start-wolfkilling.sh`,FastAPI 监听 8000
- [ ] 平板开 WiFi 热点(SSID 任意,密码任意)
- [ ] 平板点 APK 图标 → 弹 prompt 输 `http://127.0.0.1:8000` → 进法官台
- [ ] 平板横屏锁定(转 90° UI 不变)

### 9.2 玩家加入
- [ ] 玩家手机连平板热点
- [ ] 浏览器开 `http://192.168.x.1:8000/`,看到加入页
- [ ] 玩家填座位 + 角色,12 人齐

### 9.3 游戏流程
- [ ] 法官点"开始游戏" → 阶段推进
- [ ] 夜晚信息正确显示
- [ ] 投票发起/结算 OK
- [ ] 复盘页(`/review?key=...`)能开

### 9.4 稳定性
- [ ] 12 人长轮询 1 局,服务端日志无异常
- [ ] 法官 APK 锁屏 1 分钟,解锁 WS 自动重连
- [ ] 平板后台切到桌面再回 APK,WS 不重连失败
- [ ] 法官端"重置地址"按钮能清 localStorage,下次启动重弹 prompt

### 9.5 边界
- [ ] 后端没起 → APK 进法官台后 fetch 全失败,UI 显示"后端不可达"+ 重置按钮
- [ ] 网络中断 30s → WS 自动重连恢复
- [ ] 平板 IP 变(热点重开) → 法官端"重置地址"解决

---

## 10. 后续优化(本计划外)

按 ANDROID_PLAN.md 表格排序:

| # | 优化 | 工作量 | 触发时机 |
|---|---|---|---|
| K | HTTP/2(hypercorn) | 0.5 天 | 弱网/多客户端实测 12 人有延迟再上 |
| J | 异步化(已经是 FastAPI,跳过) | - | - |
| V2 | 玩家端 APK(补推送) | 3-4 天 | 玩家坐远听不见法官喊,真要做 |
| V2 | 法官端"重置地址"按钮 UI | 0.5 天 | 用户测试反馈找不到 |
| V2 | Termux 自启动 + 锁屏保活 | 1 天 | 法官想"打开平板就开局",现在还得手动 start |

---

## 11. 决策待办

- [ ] 用户 review 本计划 → 通过/修改
- [ ] 决定 Java 17 vs Java 20(Capacitor 8 推荐 17,但 20 应该也行)
- [ ] 决定 keystore 密码存放方式(项目内明文 vs 环境变量 vs 单独保管)
- [ ] 决定 player.html 是否后续也走 APK(本计划内不做,标记为 V2)

---

**最后更新**:2026-08-20
