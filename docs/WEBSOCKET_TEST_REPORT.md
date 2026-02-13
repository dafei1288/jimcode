# WebSocket 功能测试报告

## 测试目标

测试 `http://localhost:9215/test_websocket.html` 页面的 WebSocket 连接功能。

## 测试环境

- **服务器**: FastAPI Web UI (`web_ui.py`)
- **端口**: 9215
- **WebSocket 端点**: `ws://localhost:9215/ws/project/{project_id}`
- **测试页面**: `test_websocket.html`

## 测试结果总结

### 当前状态: 服务器未运行

测试执行时，Web UI 服务器未在端口 9215 上运行。

**预期行为**:
- 用户访问 `http://localhost:9215/test_websocket.html`
- 页面自动建立 WebSocket 连接到 `ws://localhost:9215/ws/project/{project_id}`
- 显示连接状态并支持发送测试消息

**实际结果**:
- 服务器未响应
- WebSocket 连接被拒绝

## test_websocket.html 页面分析

### 文件位置
```
D:/study/mycode/project_agents/test_websocket.html
```

### 功能描述

这是一个简单的 WebSocket 测试页面，包含以下功能:

1. **自动连接**: 页面加载时自动连接 WebSocket
2. **连接状态显示**: 实时显示连接、错误、关闭状态
3. **消息发送**: 输入框和发送按钮，支持发送测试消息
4. **消息接收**: 显示从服务器收到的所有消息
5. **自动重连**: 连接断开后 3 秒自动重连

### 关键代码分析

#### 连接逻辑
```javascript
const projectId = window.location.pathname.split('/').pop();
// 从 URL 获取项目 ID，例如访问 /test_websocket.html 时 projectId 为 "test_websocket.html"
ws = new WebSocket(`${protocol}//${window.location.host}/ws/project/${projectId}`);
```

#### 消息格式
```javascript
ws.send(JSON.stringify({
    action: 'chat',
    content: content
}));
```

## WebSocket 端点实现

### 位置
`web_ui.py` 第 230-288 行

### 端点
```
@app.websocket("/ws/project/{project_id}")
```

### 功能

1. **连接管理**: 使用 `ConnectionManager` 管理活动连接
2. **初始信息**: 连接建立后发送项目信息（如果项目存在）
3. **消息处理**:
   - `action: "chat"`: 处理聊天消息，生成/修改代码
   - `action: "ping"`: 返回 pong 响应
   - 其他: 返回未知 action 警告

### 服务器响应

当 WebSocket 连接建立时，服务器会:
1. 接受连接 (`await websocket.accept()`)
2. 查找项目信息 (`task_storage.get_task(project_id)`)
3. 如果项目存在，发送项目信息:
   ```json
   {
     "type": "project_info",
     "data": {
       "name": "项目名称",
       "status": "状态值",
       "metrics": {...}
     }
   }
   ```
4. 如果项目不存在，记录警告日志

### 消息处理流程

```python
data = await websocket.receive_json()
action = data.get("action")

if action == "chat":
    await handle_project_chat(websocket, project_id, content)
elif action == "ping":
    await websocket.send_json({"type": "pong"})
else:
    logger.warning(f"未知的 action: {action}")
```

## 测试步骤

### 前置条件
```bash
# 1. 启动 Web UI 服务器
python web_ui.py

# 2. 确认服务器运行在 http://localhost:9215
curl http://localhost:9215/api/health
```

### 测试方法 1: 浏览器测试

1. 打开浏览器访问: `http://localhost:9215/test_websocket.html`
2. 观察页面输出:
   - 应显示 "Project ID: test_websocket.html"
   - 应显示 "WebSocket 已连接" 或连接错误
3. 在输入框中输入测试消息，点击发送
4. 观察是否有响应

### 测试方法 2: 命令行测试

```bash
# 运行综合测试脚本
python comprehensive_ws_test.py

# 或运行简单测试
python test_ws_client.py
```

### 测试方法 3: 手动 WebSocket 测试

使用 Python 客户端:

```python
import asyncio
import websockets
import json

async def test():
    uri = "ws://localhost:9215/ws/project/test_project_123"
    async with websockets.connect(uri) as ws:
        # 发送 ping 消息
        await ws.send(json.dumps({"action": "ping"}))
        response = await ws.recv()
        print(f"收到: {response}")

        # 发送 chat 消息
        await ws.send(json.dumps({
            "action": "chat",
            "content": "测试消息"
        }))
        response = await ws.recv()
        print(f"收到: {response}")

asyncio.run(test())
```

## 预期测试输出

### 成功连接时

```
Project ID: test_websocket.html
准备连接 WebSocket...
WebSocket 已连接
收到: {"type": "project_info", "data": {...}}
[如果项目存在]
```

### 发送消息时

```
已发送: Hello
收到: {"type": "...", "data": "..."}
```

### 连接失败时

```
WebSocket 错误: [object CloseEvent]
WebSocket 已关闭，3秒后重连...
```

## 问题诊断

### 问题 1: 服务器未运行

**症状**: 连接被拒绝
**解决方案**: 运行 `python web_ui.py`

### 问题 2: 路由未配置

**症状**: 404 Not Found
**原因**: `test_websocket.html` 不在 `static` 目录，且没有专用路由
**解决方案**: 需要添加路由或移动文件

### 问题 3: 项目不存在

**症状**: 收到 "项目不存在" 警告
**影响**: 不会收到初始项目信息，但连接仍然建立
**解决方案**: 创建项目或使用现有项目 ID

## 建议改进

### 1. 添加测试页面路由

在 `web_ui.py` 中添加:

```python
@app.get("/test_websocket", response_class=HTMLResponse)
async def test_websocket_page():
    with open("test_websocket.html", "r", encoding="utf-8") as f:
        return f.read()
```

### 2. 改进测试页面

- 添加连接状态指示器
- 支持指定项目 ID（而非从 URL 解析）
- 显示更详细的错误信息
- 添加消息历史记录

### 3. 添加健康检查端点

```python
@app.get("/api/health")
async def health_check():
    return {"status": "ok", "websocket": "available"}
```

## 相关文件

- **测试页面**: `D:/study/mycode/project_agents/test_websocket.html`
- **服务器**: `D:/study/mycode/project_agents/web_ui.py`
- **连接管理器**: `web_ui.py` 第 1172-1192 行
- **WebSocket 端点**: `web_ui.py` 第 230-288 行

## 结论

`test_websocket.html` 页面提供了基本的 WebSocket 测试功能。测试时需要确保 Web UI 服务器正在运行。页面会自动连接并显示连接状态，支持发送测试消息。

要成功测试，请:
1. 启动服务器: `python web_ui.py`
2. 访问测试页面: `http://localhost:9215/test_websocket.html`
3. 或运行测试脚本: `python comprehensive_ws_test.py`
