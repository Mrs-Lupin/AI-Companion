from copy import deepcopy
from datetime import datetime

from .state_machine import current_stage


def little_phone(character, session, entries):
    stage_key = f"stage{current_stage(session, entries)}"
    info = deepcopy(character["phone_templates"][stage_key])
    if (session.get("proactive_count_since_reply") or 0) > 0:
        info["unsent_drafts"].insert(0, f"（刚刚存为草稿）你在{session['current_location']}走了神，还是故意不理我？")
    seen = {e["id"]: e for e in entries}
    for key in session["triggered_lore_ids"][-4:]:
        if key in seen:
            entry = seen[key]
            info["secret_notes"].append(f"【{entry['title']}】{entry['content'].split('。')[0]}。")
    return dict(info, battery=max(8, 83 - session["turn_count"] * 2),
                time=datetime.now().strftime("%H:%M"), stage_label=character["stage_secrets"][stage_key]["label"])
