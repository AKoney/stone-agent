"use strict";

const element = (id) => document.getElementById(id);
const configForm = element("config-form");
const chatForm = element("chat-form");
const workspace = element("workspace");
const key = element("api-key");
const model = element("model");
const message = element("message");
const save = element("save");
const disconnect = element("disconnect");
const send = element("send");
const stopButton = element("stop");
const pending = element("pending");
const chatBody = element("chat-body");
const messages = element("messages");
let configured = false;
let busy = true;

function setError(id, text = "") {
  const error = element(id);
  error.textContent = text;
  error.hidden = !text;
}

function updateControls() {
  for (const control of [workspace, key, model, save, disconnect]) {
    control.disabled = busy;
  }
  disconnect.hidden = !configured;
  message.disabled = busy || !configured;
  send.disabled = message.disabled || !message.value.trim();
  message.placeholder = configured ? "输入消息给 Agent" : "配置完成后开始对话";
}

function appendMessage(role, text) {
  const item = document.createElement("article");
  item.className = "message";
  item.dataset.role = role;
  const author = document.createElement("p");
  author.className = "message-author";
  author.textContent = role === "system" ? "系统" : role === "user" ? "你" : "Agent";
  const content = document.createElement("p");
  content.className = "message-content";
  content.textContent = text;
  item.append(author, content);
  messages.append(item);
  messages.hidden = false;
  element("empty-chat").hidden = true;
}

function renderStatus(state, fillForm = false) {
  configured = state.configured;
  const badge = element("connection-state");
  badge.textContent = configured ? "已配置" : "未配置";
  badge.dataset.configured = String(configured);
  const path = element("active-workspace");
  path.textContent = configured ? state.workspace : "";
  path.hidden = !configured;
  const summary = element("context-summary");
  summary.textContent = state.contextSummary || "";
  summary.hidden = !summary.textContent;
  if (fillForm) {
    workspace.value = state.workspace;
    model.value = state.model;
  }
  element("empty-title").textContent = configured ? "开始对话" : "先配置工作区";
  element("empty-detail").textContent = configured
    ? "可以问 Agent：这个工作区里有哪些文件？"
    : "填写目录路径和 API Key，即可开始对话。";
  messages.replaceChildren();
  messages.hidden = true;
  element("empty-chat").hidden = false;
  for (const item of state.messages) {
    appendMessage(item.role, item.text);
  }
  if (state.cancelled) {
    appendMessage("system", state.hasPending ? "本轮已停止。待处理消息将在下次发送时继续。" : "本轮已停止。");
  }
  chatBody.scrollTop = chatBody.scrollHeight;
  updateControls();
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options).catch(() => null);
  if (!response) {
    throw new Error("无法连接本地服务，请确认 StoneAgent 仍在运行。");
  }
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "请求失败。");
    error.state = data.configured === undefined ? null : data;
    throw error;
  }
  return data;
}

configForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;
  setError("config-error");
  busy = true;
  updateControls();
  try {
    const state = await api("/api/configure", {
      workspace: workspace.value,
      apiKey: key.value,
      model: model.value,
    });
    key.value = "";
    setError("chat-error");
    renderStatus(state, true);
  } catch (error) {
    setError("config-error", error.message);
    return;
  } finally {
    busy = false;
    updateControls();
  }
  message.focus();
});

disconnect.addEventListener("click", async () => {
  setError("config-error");
  busy = true;
  updateControls();
  try {
    const state = await api("/api/disconnect", {});
    key.value = "";
    message.value = "";
    setError("chat-error");
    renderStatus(state, true);
  } catch (error) {
    setError("config-error", error.message);
    return;
  } finally {
    busy = false;
    updateControls();
  }
  workspace.focus();
});

stopButton.addEventListener("click", async () => {
  stopButton.disabled = true;
  const request = pending.dataset.request;
  try {
    const result = await api("/api/cancel", { requestId: request });
    if (pending.dataset.request !== request) return;
    if (result.cancelled) {
      pending.textContent = "正在停止，等待当前操作结束…";
    } else {
      stopButton.disabled = false;
    }
  } catch (error) {
    if (pending.dataset.request !== request) return;
    stopButton.disabled = false;
    setError("chat-error", error.message);
  }
});

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = message.value.trim();
  if (busy || !configured || !text) return;
  setError("chat-error");
  busy = true;
  message.value = "";
  updateControls();
  appendMessage("user", text);
  const requestId = crypto.randomUUID();
  pending.dataset.request = requestId;
  pending.textContent = "Agent 正在处理…";
  pending.hidden = false;
  send.hidden = true;
  stopButton.disabled = false;
  stopButton.hidden = false;
  chatBody.scrollTop = chatBody.scrollHeight;
  try {
    renderStatus(await api("/api/chat", { message: text, requestId }));
  } catch (error) {
    if (error.state) renderStatus(error.state);
    setError("chat-error", error.message);
  } finally {
    delete pending.dataset.request;
    pending.hidden = true;
    stopButton.hidden = true;
    send.hidden = false;
    busy = false;
    updateControls();
    message.focus();
  }
});

message.addEventListener("input", updateControls);
message.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!send.disabled) chatForm.requestSubmit();
  }
});

api("/api/status")
  .then((state) => renderStatus(state, true))
  .catch((error) => {
    element("connection-state").textContent = "服务不可用";
    setError("config-error", error.message);
  })
  .finally(() => {
    busy = false;
    updateControls();
  });
