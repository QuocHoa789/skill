# Skill

Bộ prompt/skill dùng với OpenCode để phân tích và deobfuscate script Lua/Luau, Roblox và Python.

## Skills

| Skill | Mô tả |
| --- | --- |
| [`mjs-deobf`](mjs-deobf/SKILL.md) | Deobfuscation động cho Lua/Luau và Roblox script. Dùng Node `.mjs` để orchestration, Python để phân tích, và runtime envlog của `QuocHoa789/runtime`. |
| [`py-deobf`](py-deobf/SKILL.md) | Phân tích Python và Lua/Luau bằng parser, bytecode tool, symbolic execution và workflow static an toàn. Kèm script `review.py` (Python 3 + Node + Tree-sitter + Luau compiler). |

## Cài đặt

Copy thư mục skill vào thư mục cấu hình OpenCode:

```sh
mkdir -p ~/.config/opencode/skills
cp -r mjs-deobf py-deobf ~/.config/opencode/skills/
```

Cài dependency cho `py-deobf/scripts`:

```sh
cd ~/.config/opencode/skills/py-deobf/scripts
npm ci --ignore-scripts --no-audit --no-fund
```

## Ghi chú an toàn

- Không chạy sample chưa tin cậy trên máy thật. Dùng môi trường cô lập, tắt network, input read-only và giới hạn tài nguyên.
- Không đưa toàn bộ sample vào prompt hay log. Chỉ đọc metadata và các đoạn đầu/cuối có giới hạn.
- Không đưa credential, webhook hay dữ liệu cá nhân vào script phân tích.
