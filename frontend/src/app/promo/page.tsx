import type { Metadata } from "next";
import PromoLanding from "@/components/PromoLanding";

export const metadata: Metadata = {
  title: "暗夜互动剧场 | Velvet · 绮幕",
  description: "在十二位主角、八种题材中挑一场对手戏。亲自接下一句台词，揭开未发的草稿，掌镜四幕故事。",
};

export default function PromoPage() {
  return <PromoLanding />;
}
