import {
  Heart,
  MapPin,
  Shirt,
  Smile,
  LockKeyhole,
  KeyRound,
  ShieldCheck,
  Zap,
  PanelLeftClose,
  BookKey,
} from "lucide-react";
import type { Session, Profile, Lore } from "@/lib/types";
import { Portrait } from "./UI";

export function Dossier({
  s,
  c,
  hide,
  inspect,
}: {
  s: Session;
  c: Profile;
  hide?: () => void;
  inspect: (l: Lore) => void;
}) {
  const stats = [
    [Heart, "好感度", s.affection],
    [ShieldCheck, "信任度", s.trust],
    [Zap, "戏剧张力", s.tension],
  ] as const;
  return (
    <div className="dossier">
      <Portrait character={c} className="cover" />
      {hide && (
        <button className="hide" onClick={hide} title="隐藏档案 / 全屏场景">
          <PanelLeftClose />
          隐藏档案
        </button>
      )}
      <div className="profile-info">
        <div className="flex gap-3 items-center">
          <h2 className="truncate">{c.name}</h2>
          <span className="stage-label">{s.stage_label}</span>
        </div>
        <div className="pills">
          <span>
            <Smile />
            {s.current_mood}
          </span>
          <span>
            <MapPin />
            {s.current_location}
          </span>
          <span>
            <Shirt />
            {s.character_outfit}
          </span>
        </div>
        <div className="stats">
          {stats.map(([Icon, label, value]) => (
            <div key={label}>
              <span>
                <Icon />
                {label}
                <b>{value}</b>
              </span>
              <div>
                <i style={{ width: Math.abs(value) + "%" }} />
              </div>
            </div>
          ))}
        </div>
        <h3>
          <BookKey /> 过往秘密 · 故事书{" "}
          <small className="ml-auto">
            隐藏线索 {s.unlocked_secret_count} / {c.secret_count}
          </small>
        </h3>
        {c.lorebook.length ? (
          <div className="matrix">
            {c.lorebook.map((l, i) => (
              <button
                key={l.id}
                className={l.is_unlocked ? "gold" : ""}
                title={l.is_unlocked ? l.title : "未解锁的线索 " + (i + 1)}
                onClick={() => inspect(l)}
              >
                {l.is_unlocked ? <KeyRound /> : <LockKeyhole />}
                {String(i + 1).padStart(2, "0")}
              </button>
            ))}
          </div>
        ) : (
          <small>此角色卡未附带故事书。</small>
        )}
      </div>
    </div>
  );
}
