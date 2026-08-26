# 政治資金使途マップ — データ更新パイプライン

東京都選挙管理委員会が公表している政治資金収支報告書 PDF を取得し、Gemini 2.0 Flash-Lite で支出明細を抽出、住所をジオコードして、Web マップ用 GeoJSON を更新します。

## 1. 準備

Python 3.11 以降。プロジェクト直下で:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

追加で必要なもの:

1. [Google AI Studio](https://aistudio.google.com/apikey) の API キーを `.env` に `GEMINI_API_KEY=` として書く
2. PDF の画像化に [Poppler](https://github.com/osberkan/poppler-windows/releases) が必要です。`pdftoppm` が PATH にない場合は `.env` に `POPPLER_PATH=C:\poppler\Library\bin` を書いてください。

接続確認:

```powershell
py ingest_reports.py --check-env
```

## 2. 抽出の流れ

1. `pypdf` / OCR で「その14」「その15」が含まれるページだけ特定。見つからなければ支出0件としてキャッシュし Gemini は呼ばない
2. 該当ページだけ `pdf2image` で JPEG 化（PDF 全体は送らない）
3. Gemini `gemini-3.6-flash`（JSON 構造化出力）で支出行を抽出
4. 完了した PDF は `tmp/parsed/{sha256}.json` に保存。再実行時はスキップ

## 3. 実行

PDF を 5 件まで取得して停止（Gemini は呼ばない）:

```powershell
py ingest_reports.py --dry-run --limit 5
```

保存済み PDF の未解析分だけ処理:

```powershell
py ingest_reports.py --from-pdf-dir tmp/pdfs --workers 1
```

`--limit` なしの本実行は、令和6年分定期公表配下を全件巡回します。`tmp/parsed/` にある解析済み PDF は Gemini を呼びません。

```powershell
py ingest_reports.py --workers 1
```

途中で止めても、同じコマンドをもう一度実行すれば未解析分から再開します。

出力:

- `tmp/pdfs/` — ダウンロードした PDF
- `tmp/parsed/{sha256}.json` — PDF 1件ごとの抽出結果（レジューム用）
- `data/extracted_expenditures.json` — 全件をまとめた抽出結果
- `output/payees.geojson` / `web/public/data/payees.geojson` — 地図用

ネットワークなしの構文チェック:

```powershell
py ingest_reports.py --self-check
```

解析済みキャッシュだけで地図を更新:

```powershell
py ingest_reports.py --from-parsed --skip-nominatim
```

## 4. よく使うオプション

| オプション | 内容 |
|---|---|
| `--limit N` | 未処理の新規 PDF を最大 N 件だけ Gemini 処理 |
| `--model gemini-3.6-flash` | Gemini モデル（不通なら gemini-3.5-flash-lite） |
| `--dpi 160` | ページ画像の解像度 |
| `--workers 1` | Gemini の並列数 |
| `--force-extract` | 解析済みキャッシュを無視して再解析 |
| `--from-pdf-dir tmp/pdfs` | 保存済み PDF だけ再解析 |
| `--from-parsed` | tmp/parsed から GeoJSON だけ再生成 |
| `--no-web` | フロント用ファイルを上書きしない |

## 5. ジオコーディング

同じ住所は `.geocode_cache.json` に保存し、再実行時は API を呼びません。順に:

1. 国土地理院 住所検索 API
2. HeartRails Geo API
3. （任意）Geocoding.jp
4. Nominatim

読み取りは誤る可能性があるため、公開前に原 PDF と突き合わせてください。
