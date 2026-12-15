import "./globals.css";
import "./stage.css";
export const metadata = { title: "Velvet · 绮幕", description: "走进角色的过往，一起写下接下来的故事。" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
