# Artifact 协议（xnovel 内部版）

所有写作工作流输出必须落为 project_artifacts。

## Artifact JSON

```json
{
  "rel_path": "设定/角色/主角.md",
  "kind": "setting",
  "title": "主角",
  "content": "# 主角\n\n..."
}
```

## kind 枚举建议

- `setting`：设定
- `outline`：大纲、卷纲、细纲
- `chapter`：正文
- `tracking`：伏笔、时间线
- `note`：笔记
- `analysis`：拆文/对标分析
- `revision`：润色/去 AI 味报告

## 长篇项目必备文件

```text
设定/题材定位.md
设定/关系.md
设定/世界观/背景设定.md
设定/角色/主角.md
大纲/大纲.md
追踪/伏笔.md
追踪/时间线.md
笔记.md
```
