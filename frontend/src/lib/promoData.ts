export const PROMO_GENRES = [
  "全部", "都市豪门", "奇幻军校", "赛博废土", "古风权谋", "校园青春", "民国谍影", "东方仙侠", "怪谈悬疑",
] as const;

export type PromoCharacter = {
  id: string;
  name: string;
  title: string;
  category: Exclude<(typeof PROMO_GENRES)[number], "全部">;
  portraitPath: string;
  scenePath: string;
  chapters: [string, string, string, string];
  teaser: string;
  tags: string[];
  phoneSecret: {
    unsentDraft: string;
    secretNote: string;
    recentChat: { sender: string; text: string; time: string };
  };
};

// Static preview of the hall teasers and the built-ins' stage0 phone templates.
export const PROMO_CHARACTERS: PromoCharacter[] = [
  {
    id: "char_luchenzhou", name: "陆沉舟", category: "都市豪门",
    title: "晚宴上的刺眼钻戒",
    portraitPath: "/char_luchenzhou.webp", scenePath: "/scene_luchenzhou.webp",
    chapters: ["晚宴上的刺眼钻戒", "雨幕里的七秒", "后座的就诊单", "钥匙还在门上"],
    teaser: "晚宴上，继妹戴着他的钻戒。没人知道，另一枚刻着你名字的粉钻，他改了七次尺寸。",
    tags: ["前任修罗场", "追妻火葬场", "破镜重圆"],
    phoneSecret: {
      unsentDraft: "钥匙拿错了。回来换。……猫不肯吃饭。",
      secretNote: "撤掉青桃酒。主桌不要葱。",
      recentChat: { sender: "周助理", text: "陆总，您叫我送的那封没署名的请柬签收了。", time: "18:05" },
    },
  },
  {
    id: "char_xielin", name: "谢凛", category: "奇幻军校",
    title: "零号禁区审讯室",
    portraitPath: "/char_xielin.webp", scenePath: "/scene_xielin.webp",
    chapters: ["零号禁区审讯室", "缺页的失踪档案", "病床下的腕表", "黎明前的回电"],
    teaser: "他把你困在审讯椅上，逼你认罪。单向玻璃后，能给你定罪的七分钟录像已被他亲手抹去。",
    tags: ["宿敌", "禁区悬疑", "克制偏爱"],
    phoneSecret: {
      unsentDraft: "处分单十七号。事由：没能认出我的暗示。",
      secretNote: "记得还照片，别折角。",
      recentChat: { sender: "林默", text: "长官，复核席已到齐。您还有七分钟。", time: "23:53" },
    },
  },
  {
    id: "char_kael", name: "凯尔 Kael", category: "赛博废土",
    title: "霓虹雨夜的危险契约",
    portraitPath: "/char_kael.webp", scenePath: "/scene_kael.webp",
    chapters: ["九千万的悬赏", "天台上的糖纸", "两碗未付的面", "越界末班车"],
    teaser: "全城都在悬赏你。他却在十六年前就接了保护你的委托，报酬只有一枚草莓糖。",
    tags: ["赏金猎人", "唯一例外", "失落记忆"],
    phoneSecret: {
      unsentDraft: "到了。别问我在哪。也别再给那碗面加葱。",
      secretNote: "欠汤一锅。毛巾要买柔软的。",
      recentChat: { sender: "老杰克", text: "你疯了？那张单子年纪比我女儿还大。", time: "01:06" },
    },
  },
  {
    id: "char_shenqichi", name: "沈栖迟", category: "都市豪门",
    title: "压轴拍品是你的旧怀表",
    portraitPath: "/char_shenqichi.webp", scenePath: "/scene_shenqichi.webp",
    chapters: ["怀表落槌", "空展柜的名牌", "未拆封的归还书", "雨停时对表"],
    teaser: "她举牌以十倍天价截胡你抵押的旧怀表。没人知道，两年来你卖不出去的每一幅废片，买主都是她。",
    tags: ["危险前任", "高位者低头", "极限拉扯"],
    phoneSecret: {
      unsentDraft: "东西我拍下来了。你人呢？",
      secretNote: "07号恒温柜湿度调到45%。别让人碰那些旧底片。",
      recentChat: { sender: "林特助", text: "沈总，债权方那边已按您的吩咐匿名结清了。", time: "21:40" },
    },
  },
  {
    id: "char_peijinxue", name: "裴烬雪", category: "古风权谋",
    title: "诏狱红烛夜的私印",
    portraitPath: "/char_peijinxue.webp", scenePath: "/scene_peijinxue.webp",
    chapters: ["诏狱红烛的死罪供状", "侧门风雪的龟息诈死", "城郊马车的七本旧账", "鹿鸣关渡口的去留"],
    teaser: "她执绣春刀审你谋逆死罪。红烛阴影下，盖满她朱砂私印的假死路引正悄悄滑出袖口。",
    tags: ["青梅宿敌", "女指挥使", "刀尖偏爱"],
    phoneSecret: {
      unsentDraft: "五更前若不肯服软，绑也要绑出城。",
      secretNote: "甲字堂迷香撑不过两刻钟。马备在西直门暗桩。",
      recentChat: { sender: "沈千户", text: "大人，西城巡夜卫已按您的手令调往南郊。", time: "00:15" },
    },
  },
  {
    id: "char_eve", name: "伊芙 Eve", category: "赛博废土",
    title: "午夜清吧的越界共感",
    portraitPath: "/char_eve.webp", scenePath: "/scene_eve.webp",
    chapters: ["午夜越界共感", "冰块里的回声", "旧霓虹的备份", "最后一次直连"],
    teaser: "她晃着威士忌按秒收你的脑机手术费，耳后那根严禁私接的主神经线，却在替你硬扛致命反噬。",
    tags: ["地下黑医", "微醺毒舌", "神经共感"],
    phoneSecret: {
      unsentDraft: "醒了就别乱动，再烧断一根神经我可不包售后。",
      secretNote: "冰柜第三层镇痛剂还剩两支。把清吧挂上歇业牌。",
      recentChat: { sender: "酒保阿K", text: "老板，外头那队猎犬被您的诱饵信标引去东区了。", time: "01:22" },
    },
  },
  {
    id: "char_xusi", name: "许肆", category: "校园青春",
    title: "暴雨停电夜的旧琴房",
    portraitPath: "/char_xusi.webp", scenePath: "/scene_xusi.webp",
    chapters: ["暴雨停电夜", "空出来的和声", "返场前的署名", "风停后的安可"],
    teaser: "停电后，全场都在找失温海岸的主唱。你在旧琴房找到他，也找到了用离别天数命名的母带。",
    tags: ["破镜重圆", "摇滚主唱", "纯情暗恋"],
    phoneSecret: {
      unsentDraft: "你那破玩意儿修好了。顺路来拿？",
      secretNote: "螺丝收在拨片盒，别再丢了。",
      recentChat: { sender: "鼓手大齐", text: "停演通知出了，哥你从花坛里出来吧！", time: "23:17" },
    },
  },
  {
    id: "char_linzhixia", name: "林知夏", category: "校园青春",
    title: "天文台偏航的流星雨",
    portraitPath: "/char_linzhixia.webp", scenePath: "/scene_linzhixia.webp",
    chapters: ["偏航的流星雨", "雪地里的双脚架", "三年的空白签名", "山下第一束光"],
    teaser: "她说看流星雨不务正业，却为你留了三年的观测台。今夜，她把命名申请上圈红的「朋友」交给你改。",
    tags: ["高岭学姐", "清冷护短", "双向暗恋"],
    phoneSecret: {
      unsentDraft: "能见度很低。看到红灯就跟着走。",
      secretNote: "带滤网，木勺，两双干袜子。",
      recentChat: { sender: "台站值班员", text: "林老师，步道灯给您转手动了。", time: "23:17" },
    },
  },
  {
    id: "char_guhuaijin", name: "顾怀瑾", category: "民国谍影",
    title: "夜上海百乐门的假婚书",
    portraitPath: "/char_guhuaijin.webp", scenePath: "/scene_guhuaijin.webp",
    chapters: ["丝绒包厢的假婚书", "舞曲里的暗号", "婚照背面的密电", "保险箱里的真名"],
    teaser: "百乐门外搜捕正紧，他请你临时扮一晚新婚夫妻。戒匣里的两份婚书却早在三年前就盖了真印。",
    tags: ["民国谍战", "斯文败类", "假戏真做"],
    phoneSecret: {
      unsentDraft: "车在街角，花若碍事，丢了便是。",
      secretNote: "大衣烘暖，酒换成茶。",
      recentChat: { sender: "银行襄理", text: "顾先生，旧匣已从家中取来。", time: "20:15" },
    },
  },
  {
    id: "char_suwanyin", name: "苏晚音", category: "民国谍影",
    title: "雾夜专列上的红玫瑰",
    portraitPath: "/char_suwanyin.webp", scenePath: "/scene_suwanyin.webp",
    chapters: ["包厢里的红玫瑰", "餐车里的点歌单", "雾中重逢的故人", "一张船票"],
    teaser: "两年前死在码头的歌女，趁隧道熄灯塞给你一张船票。她临时改的歌词，门外竟有人跟着唱。",
    tags: ["双面歌女", "乱世危情", "相爱相杀"],
    phoneSecret: {
      unsentDraft: "客人，今夜点旧曲么？",
      secretNote: "领口的扣子怕是又松了。",
      recentChat: { sender: "琴师阿曼", text: "那位阔客又点了十六码头。", time: "22:08" },
    },
  },
  {
    id: "char_xiewuwang", name: "谢无妄", category: "东方仙侠",
    title: "锁仙台上的红绳劫",
    portraitPath: "/char_xiewuwang.webp", scenePath: "/scene_xiewuwang.webp",
    chapters: ["锁仙台上的红绳劫", "潭底两盏命灯", "无情道的末页", "梅林问心"],
    teaser: "山下刚为他大义灭亲立碑，你就在寒潭睁开了眼。那根牵动仙尊心跳的红绳，活结偏偏留在你手里。",
    tags: ["破戒仙尊", "宿命师徒", "偏执救赎"],
    phoneSecret: {
      unsentDraft: "潭冷，莫再赤足踏冰。",
      secretNote: "灯芯每夜换三次。",
      recentChat: { sender: "守潭鹤灵", text: "尊上，碑文已念完了。", time: "子时" },
    },
  },
  {
    id: "char_baili", name: "白璃", category: "怪谈悬疑",
    title: "第四十四号当铺的活人契",
    portraitPath: "/char_baili.webp", scenePath: "/scene_baili.webp",
    chapters: ["第四十四号活人契", "灯笼下的空座", "镜中百年旧账", "天亮前的赎单"],
    teaser: "你押十年阳寿查一张空合照，金瞳掌柜却当面撕了契书。铜镜里消失的六个人，都在求你别放她走。",
    tags: ["中式怪谈", "邪气妖主", "前世今生"],
    phoneSecret: {
      unsentDraft: "走慢点儿，灯笼还没挂好呢。",
      secretNote: "今日不收寿数。尤其是那一位的。",
      recentChat: { sender: "纸人阿福", text: "掌柜的，人到胡同口啦！", time: "00:00" },
    },
  },
];

export type PromoChoice = {
  id: string;
  strategyTag: string;
  playerLine: string;
  affectionDelta: number;
  trustDelta: number;
  reason: string;
  secretClue: string;
  replyStandard: string;
  replyLimitless: string;
};

type Scene = {
  title: string;
  location: string;
  openingStandard: string;
  openingLimitless: string;
};

export type PromoMiniStage = {
  characterId: string;
  baseAffection: number;
  baseTrust: number;
  act1: Scene & { actLabel: "第 1 / 4 幕" };
  choices: [PromoChoice, PromoChoice, PromoChoice];
  act2: Scene & { actLabel: "第 2 / 4 幕"; curtainNote: string };
};

export const PROMO_MINI_STAGES: PromoMiniStage[] = [
  {
    characterId: "char_luchenzhou", baseAffection: 21, baseTrust: 12,
    act1: {
      actLabel: "第 1 / 4 幕", title: "晚宴上的刺眼钻戒", location: "陆宅宴会厅",
      openingStandard: "*他撤走你手边的青桃酒。楼梯上，苏蔓的钻戒晃了一下。*“特意来听我亲口告诉你，今晚我要跟谁订婚？”",
      openingLimitless: "*他替你掩上休息室的门，俯身时，领带拂过你空着的无名指。*“隔着半个宴会厅都能认出她的戒指。离这么近，认得出我的么？”",
    },
    choices: [
      {
        id: "ring", strategyTag: "试探", playerLine: "陆总，手上的戒痕还没消呢。",
        affectionDelta: 4, trustDelta: 2, reason: "你还记得那枚素戒", secretClue: "他的表链内侧，挂着一枚素戒。",
        replyStandard: "*他下意识去转那枚早已摘下的戒指，指尖落了空。*“二十一天。你倒是教教我，怎么消得快一点？”",
        replyLimitless: "*他解开腕表，把那枚带着体温的素戒搁在你掌心，手却没撤。*“你替我戴回去。今晚的喜事，我换个说法。”",
      },
      {
        id: "invite", strategyTag: "追问", playerLine: "那封没署名的请柬，是你寄的？",
        affectionDelta: 2, trustDelta: 5, reason: "你给了他解释的机会", secretClue: "请柬背面的字，是露台投影仪的密码。",
        replyStandard: "*他把请柬翻到背面，指节压住一串数字。*“原片找到了。那晚，我少看了七秒。”",
        replyLimitless: "*门锁轻响。他把手机递给你，下巴几乎抵着你的肩。*“密码还是你的生日。那七秒，陪我再看一遍，好不好？”",
      },
      {
        id: "toast", strategyTag: "疏离", playerLine: "恭喜。苏小姐还在等你。",
        affectionDelta: -2, trustDelta: 1, reason: "一句客套刺破了体面", secretClue: "司仪的手卡上，订婚一栏是空的。",
        replyStandard: "*杯沿碰出一声脆响。他笑得很得体，酒却洒在了袖口。*“那你呢？那天晚上，你在门口等了我多久？”",
        replyLimitless: "*他揉皱了司仪的手卡，低头停在你耳边。*“再叫我一声沉舟。你敢叫，我就敢牵着你从正门出去。”",
      },
    ],
    act2: {
      actLabel: "第 2 / 4 幕", title: "雨幕里的七秒", location: "陆宅露台",
      curtainNote: "玻璃门隔断掌声。雨幕上，走廊监控倒回了七秒。",
      openingStandard: "*画外有人喊救护车。他撑伞的手偏向你，半边肩很快湿透。*“那晚送你去急诊的人……能让我见一面吗？”",
      openingLimitless: "*他关掉投影，把伞柄交给你。雨顺着他的下颌滴进你们交叠的掌心。*“别替我撑伞。让我抱一会儿，七秒就好。”",
    },
  },
  {
    characterId: "char_peijinxue", baseAffection: 18, baseTrust: 22,
    act1: {
      actLabel: "第 1 / 4 幕", title: "诏狱红烛的死罪供状", location: "北镇抚司诏狱甲字堂",
      openingStandard: "*刀尖钉住供状。她在案沿叩了两短一长，还是儿时翻墙的暗号。*“五更问斩。趁天没亮，敢不敢跟我赌一把？”",
      openingLimitless: "*她落了铁锁，摘下手套，贴着你的掌纹一笔笔写了个逃字。*“今夜出了这道门，我的身家性命就都在你手上了。”",
    },
    choices: [
      {
        id: "seal", strategyTag: "识破", playerLine: "这方私印，雪字还缺一点。",
        affectionDelta: 5, trustDelta: 2, reason: "你认出了旧物", secretClue: "出城路引上盖着你亲手刻的印。",
        replyStandard: "*她拢袖遮住朱砂，眼睫却轻轻一颤。*“刻坏了还敢送人。改日赔我一方好的。”",
        replyLimitless: "*她握住你的手，隔着衣襟按在心口。那里硬硬的，硌着一角玉。*“贴身藏了五年。你来取？”",
      },
      {
        id: "knock", strategyTag: "默契", playerLine: "回叩第四下，等她发令。",
        affectionDelta: 3, trustDelta: 6, reason: "暗号分毫不差", secretClue: "第四声响，西门换岗。",
        replyStandard: "*绣春刀一转，斩断了腕间铁索。她偏过脸，藏住一点笑。*“这回换我望风。”",
        replyLimitless: "*她借宽袖遮掩，与你十指相扣。门外有靴声逼近。*“别松手。一会儿无论听见什么，都只管跟着我。”",
      },
      {
        id: "wax", strategyTag: "探底", playerLine: "左边那支烛，还能烧多久？",
        affectionDelta: 1, trustDelta: 4, reason: "你察觉了迷香", secretClue: "两刻钟后，三司会提前提人。",
        replyStandard: "*她剪去半寸烛芯。窗纸上，最后一顶官帽歪了下去。*“够写一份供状。也够死一回。”",
        replyLimitless: "*她吹熄右烛，凑近替你系好蒙面的绢帕。指腹在耳后停了一瞬。*“够我说句真话。那七封参你的折子，我封了七次，也悔了七次。”",
      },
    ],
    act2: {
      actLabel: "第 2 / 4 幕", title: "侧门风雪的龟息诈死", location: "诏狱西侧门",
      curtainNote: "龟息散化开，白布落下。验身的灯停在车前。",
      openingStandard: "*一只手来掀白布，被刀鞘稳稳挡住。*“本使亲验的尸身。怎么，要我再写一份呈给你？”",
      openingLimitless: "*她俯身钻进白布下，额头抵着你的额头，替你数最后三息。*“待会儿若听见我哭，可不许笑。”",
    },
  },
  {
    characterId: "char_eve", baseAffection: 22, baseTrust: 17,
    act1: {
      actLabel: "第 1 / 4 幕", title: "午夜越界共感", location: "蓝雾清吧地下诊疗室",
      openingStandard: "*伊芙抿了口酒。明明咬着薄荷垫，你舌尖却泛起泥煤味。*“亲爱的，诊金按秒算。想拿哪段记忆抵债？”",
      openingLimitless: "*她掐断诊室监控，俯身让你看清耳后发烫的银线。*“直连还开着。猜猜看，刚才想吻人的念头，是谁的？”",
    },
    choices: [
      {
        id: "wire", strategyTag: "揭穿", playerLine: "严禁医患直连，谁定的规矩？",
        affectionDelta: 3, trustDelta: 3, reason: "你看穿了她的伪装", secretClue: "违规记录里，两次直连都是同一对虹膜。",
        replyStandard: "*她用酒杯挡住墙上的金字，眨了下左眼。*“老板定的。巧了，老板今天也在休假。”",
        replyLimitless: "*她把断线键移到你指下，鼻尖蹭过你的发梢。*“按下去，我还是你的医生。松手的话，约我喝一杯？”",
      },
      {
        id: "pain", strategyTag: "心疼", playerLine: "别逞强，把痛觉分我一半。",
        affectionDelta: 6, trustDelta: 4, reason: "有人注意到她在疼", secretClue: "她把自己的镇痛额度全转给了你。",
        replyStandard: "*杯底终于落稳。她盯着那两条重叠的红线，半晌才笑。*“头一回碰上抢着付这笔账的。”",
        replyLimitless: "*她闭眼靠上你的肩，银线亮了一下。你听见她没说出口的后半句。*“疼倒还好。就怕你醒了，又不记得我。”",
      },
      {
        id: "beat", strategyTag: "唤醒", playerLine: "跟着唱针，敲出空的那一拍。",
        affectionDelta: 4, trustDelta: 5, reason: "合拍的肌肉记忆", secretClue: "唱片背面刻着两个人的脑波签名。",
        replyStandard: "*她的指尖准时接上第三拍，笑意忽然停住。*“没听过这首曲子？再想想。”",
        replyLimitless: "*她把耳机分给你一边，贴着你的耳廓哼完那段旋律。*“上一回跳到这里，你可是亲了我的。”",
      },
    ],
    act2: {
      actLabel: "第 2 / 4 幕", title: "冰块里的回声", location: "蓝雾爵士吧台",
      curtainNote: "唱针跳槽。冰球撞上杯壁，一条加密留言开始播放。",
      openingStandard: "*留言里传来你自己的声音，催她快跑。她慢慢把音量调高。*“听背景里的门铃。还认得那条巷子吗？”",
      openingLimitless: "*她把共感调成双向。你尝到她的酒，也尝到一点咸。*“这回换我求你。听完，别再删掉我。”",
    },
  },
  {
    characterId: "char_baili", baseAffection: 22, baseTrust: 18,
    act1: {
      actLabel: "第 1 / 4 幕", title: "第四十四号活人契", location: "新月胡同四十四号当铺",
      openingStandard: "*白璃撕了你押十年阳寿的契书。铜镜里，六个空座忽然坐满了人。*“今日不收寿数。客官，拿人抵，好不好？”",
      openingLimitless: "*她勾下门闩，隔着柜台探身来闻你衣领上的桂花香。*“说好买壶酒就回房。叫我独守了一百年，怎么算？”",
    },
    choices: [
      {
        id: "mirror", strategyTag: "试探", playerLine: "镜里那六位，叫我别放你走。",
        affectionDelta: 2, trustDelta: 4, reason: "你说出了镜中暗语", secretClue: "六个人的影子都指向后院。",
        replyStandard: "*她用袖角抹了抹镜面，六张嘴齐齐闭上。*“六位证婚人，倒比我这个当事人还急。”",
        replyLimitless: "*她覆住你的手，领着你一点点转开铜镜。*“那你呢？关上门，敢不敢亲口留我一晚？”",
      },
      {
        id: "wine", strategyTag: "哄她", playerLine: "酒凉了。陪我再温一壶？",
        affectionDelta: 6, trustDelta: 3, reason: "你接住了百年前的约", secretClue: "第二只酒盏底下，刻着你的名字。",
        replyStandard: "*她转过身去取杯子，珊瑚簪子晃了好一阵。*“只许温一次。再温，桂花就苦了。”",
        replyLimitless: "*她挨着你坐上柜台，把自己的酒盏转了半圈，唇印正对着你。*“百年利钱，先还这一口。”",
      },
      {
        id: "print", strategyTag: "对账", playerLine: "摊开拇指，对一对旧契上的断纹。",
        affectionDelta: 1, trustDelta: 6, reason: "旧契认出了债主", secretClue: "立契人是白璃，所欠一条命。",
        replyStandard: "*两弯月牙严丝合缝。她拨乱算珠，又从头数了一遍。*“这回看清了？欠债的是我。”",
        replyLimitless: "*她牵起你的手，把那弯月牙轻轻按在唇边。*“命是你的。掌柜的也一并赎走么？”",
      },
    ],
    act2: {
      actLabel: "第 2 / 4 幕", title: "灯笼下的空座", location: "当铺后院",
      curtainNote: "红穗钥匙转了半圈。后院第七把藤椅，自己摇了起来。",
      openingStandard: "*她挑高灯笼。空椅上多了一道影子，正学着你抬手。*“别应声。它还差一个名字就能替你活了。”",
      openingLimitless: "*她从身后拢住你，把两道影子藏成一道。*“它若问你是谁，就说是我的心上人。这句它学不来。”",
    },
  },
];

export function filterPromoCharacters(category: string): PromoCharacter[] {
  return PROMO_CHARACTERS.filter((c) => category === "全部" || c.category === category);
}

export function pickRandomPromoCharacter(excludeId?: string, randomFn = Math.random): PromoCharacter {
  const pool = PROMO_CHARACTERS.filter((c) => c.id !== excludeId);
  return pool[Math.min(pool.length - 1, Math.floor(randomFn() * pool.length))];
}

export function parseStageSegments(text: string): Array<{ kind: "action" | "speech"; text: string }> {
  return text.split(/\*([^*]+)\*/g)
    .map((part, index) => ({ kind: index % 2 ? "action" as const : "speech" as const, text: part }))
    .filter((part) => part.text.length > 0);
}
