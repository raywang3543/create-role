#!/usr/bin/env python3
"""
从中文小说 txt 中提取指定角色的对话。

用法：
  python3 extract_dialogue.py --novel 小说.txt --character 林黛玉 --output dialogues.json
  python3 extract_dialogue.py --novel 小说.txt --character 萧炎 --aliases "炎哥,少爷" --output dialogues.json
"""

import re
import json
import argparse
from collections import Counter
from pathlib import Path

# 中文说话动词（在角色名后出现，说明角色在说话）
SPEECH_VERBS = (
    "说|道|问|答|笑|喝|喊|叫|骂|哼|嗤|嘲|叹|续|吩咐|补充|提议|建议|反问|追问|"
    "低声|轻声|冷声|厉声|柔声|缓缓|淡淡|缓声|沉声|冷冷|淡然|微笑|苦笑|大笑|"
    "冷笑|点头|摇头|皱眉|沉吟|沉默|轻叹|长叹|大喝|厉喝|回答|应道|开口"
)

# 对话引号模式（中文书籍常用）
QUOTE_PATTERNS = [
    r'「([^」]{1,200})」',   # 「」
    r'『([^』]{1,200})』',   # 『』
    r'"([^"]{1,200})"',      # ""（弯引号）
    r'"([^"]{1,200})"',      # ""（直引号）
    r'\'([^\']{1,200})\'',   # ''
]


def build_character_pattern(character: str, aliases: list[str]) -> re.Pattern:
    """构建匹配角色名的正则，支持名字前后有称谓词缀。"""
    names = [re.escape(character)] + [re.escape(a) for a in aliases]
    name_group = '|'.join(names)
    # 匹配：角色名（可能带"小/老/大"前缀）后跟说话动词，再跟标点+对话
    pattern = (
        rf'(?:^|[\s，。！？；：、…—])'
        rf'(?:[\u4e00-\u9fa5]{{0,2}})?'  # 可选称谓前缀
        rf'({name_group})'
        rf'[\u4e00-\u9fa5]{{0,4}}'        # 可选修饰词
        rf'(?:{SPEECH_VERBS})'
        rf'[，：:「『""\']?'
        rf'([^。！？\n「『""]{4,150}[。！？…」』""]?)'
    )
    return re.compile(pattern, re.MULTILINE)


def extract_quoted_near_character(text: str, character: str, aliases: list[str], window: int = 80) -> list[str]:
    """
    在角色名附近（前后 window 个字符）查找引号内的对话。
    用于补充正则漏掉的独立引号对话。
    """
    all_names = [character] + aliases
    results = []

    for quote_pat in QUOTE_PATTERNS:
        for m in re.finditer(quote_pat, text):
            quote_text = m.group(1).strip()
            if len(quote_text) < 4:
                continue
            # 检查引号前后是否有角色名
            start = max(0, m.start() - window)
            end = min(len(text), m.end() + window)
            context = text[start:end]
            if any(name in context for name in all_names):
                results.append(quote_text)

    return results


def extract_dialogues(novel_path: str, character: str, aliases: list[str], max_dialogues: int = 500) -> dict:
    """主提取函数，返回结构化结果。"""
    path = Path(novel_path)
    if not path.exists():
        return {"error": f"文件不存在: {novel_path}"}

    # 尝试常见编码
    text = None
    for encoding in ['utf-8', 'gbk', 'gb2312', 'utf-8-sig']:
        try:
            text = path.read_text(encoding=encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue

    if text is None:
        return {"error": "无法读取文件，请确认编码格式（支持 utf-8/gbk）"}

    all_names = [character] + aliases
    dialogues = []
    seen = set()

    # 方法1：角色名 + 说话动词 + 对话内容
    char_pattern = build_character_pattern(character, aliases)
    for m in char_pattern.finditer(text):
        dialogue = m.group(2).strip()
        if dialogue and dialogue not in seen and len(dialogue) >= 4:
            seen.add(dialogue)
            # 获取上下文（前50字）
            ctx_start = max(0, m.start() - 50)
            context = text[ctx_start:m.start()].strip()[-50:]
            dialogues.append({
                "text": dialogue,
                "context": context,
                "method": "verb_match"
            })

    # 方法2：引号内容 + 角色名附近
    quoted = extract_quoted_near_character(text, character, aliases)
    for q in quoted:
        if q not in seen:
            seen.add(q)
            dialogues.append({
                "text": q,
                "context": "",
                "method": "quote_match"
            })

    # 限制数量，优先保留 verb_match（更准确）
    verb_matches = [d for d in dialogues if d["method"] == "verb_match"]
    quote_matches = [d for d in dialogues if d["method"] == "quote_match"]

    # 均匀采样，确保覆盖全书
    def sample_evenly(lst, n):
        if len(lst) <= n:
            return lst
        step = len(lst) / n
        return [lst[int(i * step)] for i in range(n)]

    selected = sample_evenly(verb_matches, int(max_dialogues * 0.7))
    selected += sample_evenly(quote_matches, int(max_dialogues * 0.3))
    selected = selected[:max_dialogues]

    # 统计词频（用于口头禅分析）
    all_text = ' '.join(d["text"] for d in selected)
    # 简单2-4字词频统计
    word_freq = Counter()
    for n in [2, 3, 4]:
        for i in range(len(all_text) - n + 1):
            word = all_text[i:i+n]
            if re.match(r'^[\u4e00-\u9fa5]+$', word):
                word_freq[word] += 1

    top_phrases = [(w, c) for w, c in word_freq.most_common(50) if c >= 3]

    # 计算平均对话长度
    avg_len = sum(len(d["text"]) for d in selected) / max(len(selected), 1)

    return {
        "character": character,
        "aliases": aliases,
        "novel_file": novel_path,
        "total_found": len(dialogues),
        "selected_count": len(selected),
        "avg_dialogue_length": round(avg_len, 1),
        "top_phrases": top_phrases[:30],
        "dialogues": selected,
        "preview": [d["text"] for d in selected[:10]]  # 前10条预览
    }


def main():
    parser = argparse.ArgumentParser(description="提取小说角色对话")
    parser.add_argument("--novel", required=True, help="小说 txt 文件路径")
    parser.add_argument("--character", required=True, help="角色名")
    parser.add_argument("--aliases", default="", help="别名，逗号分隔")
    parser.add_argument("--output", default="/tmp/role_dialogues.json", help="输出 JSON 路径")
    parser.add_argument("--max", type=int, default=500, help="最大提取对话数")
    args = parser.parse_args()

    aliases = [a.strip() for a in args.aliases.split(',') if a.strip()] if args.aliases else []

    print(f"正在提取《{Path(args.novel).stem}》中「{args.character}」的对话...")
    result = extract_dialogues(args.novel, args.character, aliases, args.max)

    if "error" in result:
        print(f"错误: {result['error']}")
        return 1

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    print(f"完成！共找到 {result['total_found']} 条对话，已保存 {result['selected_count']} 条")
    print(f"平均对话长度：{result['avg_dialogue_length']} 字")
    print(f"高频短语 Top 10：{[p[0] for p in result['top_phrases'][:10]]}")
    print(f"\n前5条对话预览：")
    for i, d in enumerate(result['dialogues'][:5], 1):
        print(f"  {i}. {d['text'][:60]}...")
    print(f"\n结果已保存到：{args.output}")
    return 0


if __name__ == "__main__":
    exit(main())
