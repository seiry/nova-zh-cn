# NOVA 中文外挂（NOVA-CN）

给 [NOVA](../DEVELOPERS.md) 增加中文界面，上游源码只动了文本绘制的几行（见下）。

| 首页 | S9 风格菜单 | 胶片架 |
|---|---|---|
| ![首页](docs/home.png) | ![S9 菜单](docs/s9-menu.png) | ![胶片架](docs/shelf.png) |

接线方式：`cn/src/i18n_renamed.c` 把 `src/i18n.c` 整个
`#include` 进来，只在编译前把它的公开符号改名成 `real_tr()`、`real_i18n_glyph()`……；`cn/src/cn_hooks.c` 重新
定义这些常规名字，中文时转给本目录的引擎，否则转给 `real_*`。`gfx.c`、`menu.c`、`pages.c`、`s9menu.c`、
`feat.c` 照旧调用 `tr()` / `i18n_glyph()` / `i18n_tick()`，不需要知道外挂存在。升级上游时重跑一次构建即可。

上游改动都在文本路径上，与语言无关。除了原本就溢出的长帮助，英文和其它语言的画面逐像素不变（`test/cnperf`、
`test/cnfilm` 逐字节比对）：

* `i18n.h` 多一个 `i18n_adv16()`：量宽度时问字宽，不取字形。上游实现恒返回 0（它的字形包常驻 RAM）。
* `gfx.c` 的 `text16()` 和 `s9menu.c` 的 `txt_raw()`：码位高于字体自带的最大码位（`g_font_top()`）就不再
  线性扫字表；只量不画时先问 `i18n_adv16()`。
* `s9menu.c` 的 `wrap_lines()`：按完整码位前进，可以在汉字之间断行（`，。、；：？！）」』》` 不放行首），
  解码遇到被截断的多字节序列时停在结束符上。
* `s9menu.c` 的 `draw_help()`：帮助太长时依次缩到 SX_COND、SX_SMALL 字号，并裁在 DISP. 按钮上方。原来英文的
  长帮助（如 Min. shutter speed）就会压住按钮，现在中英文都留在框里。
* `ui.c` 的 `ui_wrap()`：也可以在汉字之间断行（规则同上，`cjk_breaks_before()` 放在 `gfx.c`）。原来中文帮助
  只能在拉丁词前后的空格处断行，没有空格就整句截成一行加“…”，或者冲出右侧预览框。
* `i18n.h` 多一个 `tr_card()`：画得很少、不值得常驻 RAM 的文字（胶片简介）用它取译文，上游实现就是 `tr()`。
  `menu.c` 的 `film_desc()` 改走 `tr_card()`；详情页的工艺、类型和底部提示补上了 `tr()`。

## 目录

    cn/lang/zh.txt            中文翻译（上游 lang/<code>.txt 的格式，常驻 RAM）
    cn/lang/zh_card.txt       96 条胶片简介的译文，只放在卡上，见下文“卡上字符串”
    cn/fonts/                 梦源黑体（Dream Han Sans CN）裁剪后的子集，OFL 1.1
    cn/tools/subset_font.py   字体裁剪：译文和固件文案用到的字，每字重 11 MB -> 272 KB（源字体 Dream Han Sans 3.01）
    cn/tools/mkzh.py          生成 a:\NOVAZH.BIN（字符串表 + 字形库 + 索引 + 卡上字符串）；子集缺字会直接报错
    cn/tools/zh_verify.py     按固件的方式读回 NOVAZH.BIN，逐字形与字体重新渲染比对
    cn/src/cn.c               运行时：翻译查表、字形按需读卡、字形缓存
    cn/src/cn_hooks.c         把 tr() / i18n_*() 接到中文引擎或上游实现
    cn/src/i18n_renamed.c     上游 src/i18n.c，符号改名后编译
    cn/host/pfile.c           PC 模拟器的读卡接口与统计输出
    cn/docs/                  截图（由 cn/build-host.sh 的模拟器生成）
    cn/build-host.sh          编译 PC 模拟器（带中文），用于截图和帧耗时基准
    cn/build-cn.sh            编译带中文外挂的固件（ARM）
    cn/build-card.sh          整张卡：两个版本的 payload、卡上分发器、NOVALUTS.BIN、NOVAZH.BIN（CI 也跑它）

## 为什么中文不能像其它语言那样放进 NOVALANG.BIN

上游把语言包整个读进 RAM（`src/i18n.c`，arena 到 `0x90a800`）。SD 卡启动用的 payload 在 0x800000，
`_end` 落在 0x8fde00 —— 只剩 **51712 B**；换 0x80c000 那个链接基址只剩 7.7 KB。而中文字形六个字号加起来约
900 KB，任何情况都放不下。

之前那版汉化卡顿，是因为**测量和绘制都要读卡**：`gfx.c` 的 `text16()` 对每一行文本都先调 `raw_w()` 量宽度，
逐字符走 `i18n_glyph()`；一帧上百字，每个字一次 SD 读，就是几百毫秒。

这里的做法：

1. **测量完全不读卡。** 这 926 个字（含全角标点）在**所有字号下都恰好 1 em 宽，`bx` 恒为 0**，所以
   `advance = px*16`，量宽度不需要字形。`text16()` / `txt_raw()` 只量不画（包括画在当前条带之外的行）时
   调 `i18n_adv16()`；只量过的字在槽表里记成 len 0 的条目，下次量就是一次探测，真正要画时才读卡。
2. **字符串常驻，字形按需。** 字符串表 + 译文池约 22.7 KB 常驻 RAM，`tr()` 就是一次二分查表加指针返回；
   字形第一次画到时读 8 字节索引 + 一段 RLE，之后一直留在缓存里。
3. **缓存要"装得下并且不抖"。** 这是最难的部分，三条缺一不可（细节见 `cn.c` 里的注释）：
   * 哈希必须混合：直接对乘积取低位，等于让 512 个槽被"相差 512 的码位"共享 —— 首页 90 个不同的字形
     因此变成 18870 次读卡、18 ms/帧。
   * 冲突不能让双方互相驱逐：改成线性探测的开放寻址，只有表满才会丢字。
   * 空间不够要压缩而不是清空：78 个活跃字形只占 11 KB，却因为"替换时新旧大小不匹配"的碎片塞满 36 KB，
     一清空就得整屏重读。改成按偏移打包压紧即可。

## 内存占用（实测，v1.3 release，2026-12-16）

    arena（_end 0x8ff600 到 0x90a800）  45568 B      build-cn.sh 会打印真实值（v1.2 也是 45568 B）
      strtab    755 x 6             4530 B
      pool      译文（UTF-8）       18192 B      和英文相同的条目不进包，重复译文与公共后缀只存一份
      cpfreq    码位表 960 x 2      1920 B
      slots     256 x 12            3072 B
      --------------------------------------
      字形 arena（含预读）          17854 B      约 55 个 30 px 字形

    不在 arena 里：胶片简介的两条缓存（BSS 208 B）。冷路径（加载、预读、读简介）用 minsize 编译，
    省下的代码正好抵掉它，arena 与加简介之前相同。

**这块 RAM 就是 payload 的剩余空间：payload 每多 1 KB 代码，字形缓存就少 1 KB；常驻译文每少 1 KB，
字形缓存就多 1 KB。** 所以 `mkzh.py` 打包时把和英文一样的条目留在包外（`tr()` 本来就返回英文），相同的
译文只存一份，一条译文是另一条的结尾时直接指进去；`zh_verify.py` 逐条核对 `zh.txt` 从包里读回的结果。
缓存满时先压紧，再淘汰最久没画过的字（槽位留墓碑，探测链不断）；预读的字也是普通条目，最先让位。一屏
真正要画的字比缓存还多时，每帧都要重读一部分。200 帧读卡次数（括号里是压缩译文池之前的包）：

| arena | 首页 | S9 Interface 第 1 页 | S9 Interface 来回翻页 |
|---|---|---|---|
| 47616 B | 80 (81) | 73 (89) | 120 (182) |
| 46592 B | 81 (81) | 82 (98) | 155 (211) |
| 46080 B | 81 (81) | 87 (99) | 173 (224) |
| 45568 B | 81 (81) | 89 (106) | 184 (248) |
| 44032 B | 81 (82) | 101 (2404) | 231 (923) |
| 43008 B | 81 (82) | 732 (3580) | 432 (1293) |
| 39424 B | 1139 (7035) | 5351 (7960) | 4433 (8275) |
| 38400 B（test flavour） | 4752 (9947) | 6551 (9805) | 6664 (11152) |

四个徕卡滤镜（`gen/leica.py`）让 payload 多了 824 B。之后滤镜的影调记录改成共用：100 个滤镜只有 13 份不同的 42 字节
记录，原来每个滤镜内联一份，改成指针后省下约 3.5 KB。卡上 LUT 的 12 个槽位随后恢复（`MAXLUT` 按包的记录数推算），用掉约 1 KB。
`NOVA.CFG` 按名字和卡上文件号找回滤镜、选片和切换胶片版本时先读表、读不到就什么都不动，v1.2 又用掉 1 KB，v1.3 用掉 1.5 KB。
富士的两个书架条目（`FUJI`，记录本来就在包里）去掉选片时一次多余的检查以后净增 240 B。arena 只按 512 B 变化：`.bss` 里有个 512 B 对齐的 USB 摄像头头部（`src/usbcam.c` 的 `hdr_mem`），整个 `.bss` 因此按 512 B 对齐；v1.3 没跨台阶，v1.2 跨了一个。
现在两个固件的 release 都是 45568 B（v1.3 和 main 一样，v1.2 比 main 少 512 B），即上表 45568 B 那一行，正好在告警线上，离 S9 开始重读（44032 B 正常，43008 B 已开始）约 1.5 KB。test flavour 的中文界面在相机上仍会持续读卡。`build-cn.sh` 在
release 剩余 RAM 低于 45568 B 时告警。给 payload 加功能前先用 `test/cnperf/run.sh` 或
`-DCN_HOST_ARENA=<字节数>` 编出的模拟器量一下。

码位表按字数线性增长（每字 2 B），槽表是固定的 256 项。`cn_load()` 要求表头总量小于 arena 才肯加载，
`build-cn.sh` 在 `_end` 让剩余 RAM 低于 20480 B 时也会告警，两条线都还有余量。

槽表每项 12 B 而不是 8 B，是因为字形索引从 10 位放宽到了 16 位：`tg = tag << 16 | gi`。原来是
`tag << 10 | gi`，字库一超过 1024 字，gi 的最高位就溢进 tag，`probe()` 于是看到"另一个字体"、每帧重新读卡。
1 179 字那版正好踩中（多出来的字计数记 0、排在表尾，索引全都 ≥ 1024）。现在 926 字也远没到边界，但边界
本身不该存在。

预读只占 arena 的八分之一：它的作用是把"首帧要画 ~180 个字"从 180 次 open 变成每个字号一次连续读；
留太多会挤掉工作集，留太少首帧慢一点但很快回本。

## 换屏：一屏的缺字一次读完

菜单一帧分 10 个 48 行的条带画，每画完一条就送上屏。原来条带里每个没缓存的字都当场读卡（一次 open、两次
seek + read、一次 close），新页面因此在相机上一条一条从上往下"刷"出来。现在 `menu_frame()`（`src/menu.c`）
画条带时先不读卡：缺的字画成空白并记进槽表（len 0，`by = WANT`），这条带先不上屏；整帧画完后
`i18n_fetch_deferred()` 只开一次文件，按字库顺序（字号，再字序，也就是 blob 顺序）每个字号读一次索引区间，
再用条带缓冲区（`p_scratch()`）做窗口连续读 blob，间隔不到 16 KB 的直接读过去；然后只重画、上屏那几条条带。
菜单以外的绘制（HUD 贴图等）不经过 `menu_frame()`，照旧逐字读卡。批量读失败（坏扇区可能落在没人要的间隔里）只停掉这一批，
重画时逐字补读；只有打不开文件才暂停读卡。

模拟器里冷进各页（46080 B，`test/cnbatch/run.sh`）：首页 open 82 → 2 次、加载后的 read 162 → 10 次；
S9 Interface 第 1 页 open 100 → 6、read 198 → 14；最终画面与改前逐字节相同。

## 卡上字符串（胶片简介）

胶片架和详情页每卷胶片下面那行简介（`src/filmdb.c` 的 desc，96 条）一屏只出现一条，常驻 RAM 却要 ~5 KB，
会把 S9 菜单推过上面那道读卡悬崖。所以它们的译文（`cn/lang/zh_card.txt`）只放在 NOVAZH.BIN 末尾的卡上字符串区：

    header v2   比 v1 多 8 B：u32 card_off, u16 card_n, u16 card_rec（= 96）
    card_off    card_n x u32 id（英文 FNV-1a，升序），再 card_n 条 96 B 记录，每条以 NUL 结尾

`menu.c` 的 `film_desc()` 调 `tr_card()`。中文时先查常驻表，查不到再看两条缓存；都没有才开卡：分块扫 id 表、
读一条记录，进缓存。翻页 A、B、A 只读两次卡；卡上也没有的英文（卡里的自定义风格）同样记进缓存，不会每帧读卡。
读卡失败沿用字形的处理：这一帧先显示英文，500 ms 后重试。v1 的字库照样能加载，只是简介保持英文。

`mkzh.py` 会核对 filmdb.c 的每条简介都有译文（英文按字节比对：mkfilms.py 把简介截在 48 字节，有的末尾带空格），
译文短于 96 字节；`subset_font.py` 把这些字也裁进字体子集，缺字时 `mkzh.py` 直接停下。

## 为什么字库比译文多出 324 个字

`cn/lang/extra_chars.txt`。S9 菜单里有一部分行（`natmenu_table.inc` 里 `match == 2` 的 59 条，例如
`iHDR`、`iHandheld Night Shot`）故意不走翻译：`src/s9menu.c` 的 `row_label()` 只在 `match != 2` 时才查
`tr()`，其余直接用 `nm_title()` 拿固件自己的标题。机身语言设成中文时，那就是松下的中文 ——「智能HDR」
「智能手持夜景拍摄」「突出显示」「智能分辨率」「个人识别」。字库必须能画出这些字，否则显示成 `?`。

**这个集合是量出来的，不是猜的。** 固件那份文案不在任何能离线读到的镜像里：postboot5 只有
`<title id=...>` 那一部分（场景模式、预设），REC 菜单的文案是 UI 程序启动时在 RAM 里拼出来的
0x051dcd00..0x05204d00 那 160 KB UTF-16 块。所以 `cn/src/cn.c` 里带了个一次性诊断 `cn_dump_text()`：
卡上放一个空的 `a:\CNDUMP`，下次开机就把那块的字符位图写成 `a:\CNBITS.BIN`（8192 B，每比特一个码位）。
没有这个标记文件时它什么都不做，正常使用的卡不会被写。

2026-12-05 在 GX7MK2 v1.3、菜单语言中文下量得：那块用了 835 个不同汉字，其中 324 个 `zh.txt` 没用到，
就是 `extra_chars.txt` 里的这些。加上 `zh.txt` 的 602 个，字库 926 字 —— 与固件用字和译文用字的并集
**完全相等**，没有缺字，也没有一个多余的字。繁体和日文变体不在其中：只有把机身语言切成繁中/日文才会用到，
而这个外挂是简体中文。


## 实测性能（PC 模拟器，arena 46592 B）

| 界面 | 英文 ms/帧（`%2000`） | 中文 ms/帧（`%2000`） | 200 帧读卡次数 |
|---|---|---|---|
| 首页 | 0.38 | 0.37 | 81 |
| S9 NOVA → Interface 第 1 页 | 0.28 | 0.29 | 92 |

读卡次数是**整个 200 帧累计**，不是每帧：一屏的字形装进缓存后就不再读卡（前提是装得下，见上一节）。
这里的“读卡”是取一个字形；换屏时这些字形合成一次 open 读完（见上面“换屏”一节）。

`test/cnperf/run.sh` 把当前代码和修复前的提交放在同一组界面上对比读卡次数、截图（逐字节）、帧耗时，检查长帮助
在中英文下都不压住 DISP. 按钮，并在 AddressSanitizer 下跑帮助框。`NOVACN_FAILIO=<n>` 让加载后的 n 次 open 失败
（`NOVACN_FAILFROM=<m>` 先放过 m 次），`NOVACN_SHORTREAD=<k>` 让每第 k 次字形读取少一个字节，`NOVACN_NOPREFILL=1`
关掉预读。

`test/cnfilm/run.sh` 走遍 7 个胶片架的 97 卷胶片（架上和详情页），核对简介全部是中文、英文画面与基线逐字节相同，
并测读卡失败、损坏的记录（AddressSanitizer）、v1 字库和中文断行。两个脚本都要 `PY=<带 Pillow 的 python>` 打包字库。

## 构建

    # 固件 1.2（release + test，输出 developer/out/cn/cam/）
    cd developer && sh cn/build-cn.sh

    # 固件 1.3（输出 developer/out/cn/cam13/）
    cd developer && FW=13 sh cn/build-cn.sh

    # 整张卡（输出 developer/out/cn/card/，带 SHA256SUMS；release flavour）
    cd developer && sh cn/build-card.sh

    # PC 模拟器 + 基准（macOS 上给出 clang 的路径：CC=/opt/homebrew/opt/llvm/bin/clang）
    cd developer && sh cn/build-host.sh
    NOVACN_LANG=6 ./out/cn/sim out/cn "%200"          # 6 = 相机语言设成中文；打印 ms/帧
    NOVACN_STATS=1 NOVACN_LANG=6 ./out/cn/sim out/cn "%200"   # 退出时打印缓存统计
    ./out/cn/sim out/cn "%20 !home"                   # 截图到 out/cn/home.ppm

`FW=13` 在 `out/v13/tree` 里编译：`tools/port13/mkv13.py` 把每个固件地址重定位到 1.3 后写出这棵树，`build-cn.sh`
缺树或源码比树新时会自己生成，然后把 `cn/` 拷进树里、用 `SDK=sdk13` 编译（`cn/src/i18n_renamed.c` 按相对路径
`#include "../../src/i18n.c"`，必须看到重写后的源码）。

重定位要问固件。有 `decrypted_v12/`、`decrypted_v13/`（`GX80_ROOT`）时，mkv13 问固件，并把每个问题和答案记进
`tools/port13/v13_answers.tsv`；没有固件时（比如 CI）照这个文件回答，两种方式写出的树逐字节相同。文件里只有地址、
源码里本来就有的字节和 1.3 在补丁点上的原始字节，没有固件镜像。改动如果让 mkv13 问了新问题（新的固件地址、新的
原始字节数组），CI 会停下并提示：在本机带固件跑一次 `FW=13 sh cn/build-cn.sh`，把更新后的
`tools/port13/v13_answers.tsv` 一起提交。

GitHub Actions（`.github/workflows/card.yml`）在每个 PR 和推到 main 时跑 `cn/build-card.sh`，产物在该次运行的
Artifacts 里（`nova-zh-cn-card-<commit>`），运行摘要里有两个版本的 arena 和各文件的 sha256。工具链钉在 LLVM 23.1.7，
和本机 Homebrew 的版本一致，所以 CI 的 payload 和本机构建逐字节相同；换版本会让 arena 数字跟着变。

`build-cn.sh` 只产出 SD 卡启动的 payload（`a:\GX80LDR.BIN`，0x800000）。0x80c000 那个链接基址只有 7.7 KB
空闲 RAM，装不下外挂 —— 同一处限制本来也让 `NOVALANG.BIN` 在那个 flavour 里放不下什么，而相机实际从卡上启动的
是 payload。

## 装到卡上

卡根目录需要两个文件：

| 文件 | 内容 |
|---|---|
| `NOVA13.BIN`（或 `NOVA12.BIN`） | `out/cn/cam13/GX80LDR_nova.BIN` —— 按相机固件版本二选一，`GX80LDR.BIN` 会挑 |
| `NOVAZH.BIN` | `out/NOVAZH.BIN` —— 字符串表 + 字形库，运行时按需读 |

`NOVAZH.BIN` 缺失或损坏时 `cn_load()` 失败，`tr()` 直接返回英文原文，画面退回英文，不会白屏或卡死。


## 语言槽位

中文占 `CN_LANG = 19`（`NOVA_LANG_MAX` 是 19，`cfg.lang` 因此够用），设置里的语言行会多出第 20 项"中文"。
`cfg.lang` 是 0（Auto）时，若相机语言字节是 6 或 7（两个中文变体）就自动切到中文。

![语言列表](docs/language.png)

## 许可

* 代码：与 NOVA 相同（MIT + Commons Clause）。
* 字体：梦源黑体 Dream Han Sans CN，SIL OFL 1.1（见 `fonts/LICENSE.txt`）。仓库里只放**裁剪后的子集**。
