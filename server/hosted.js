import express from "express";
import path from "node:path";
import { app, startServer } from "./index.js";

if (typeof express !== "function") {
  throw new Error("express is required");
}

export default app;

const hosted = Boolean(process.env.VERCEL || process.env.AWS_LAMBDA_FUNCTION_NAME);
const startedDirectly = process.argv[1] && path.basename(process.argv[1]) === "server.js";
if (startedDirectly && !hosted) await startServer();
