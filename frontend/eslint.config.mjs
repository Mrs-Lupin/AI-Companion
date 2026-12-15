import { defineConfig } from "eslint/config";
import core from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";
export default defineConfig([...core, ...ts]);
