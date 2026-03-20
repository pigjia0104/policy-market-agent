import axios from "axios";

/**
 * axios 实例 — Milestone 2 添加 JWT 拦截器。
 * 当前 SSE 对话使用 fetch（useSSEChat），此实例供后续 REST API 使用。
 */
const client = axios.create({
  baseURL: (import.meta.env.VITE_API_URL || "") + "/api",
  headers: { "Content-Type": "application/json" },
});

export default client;
