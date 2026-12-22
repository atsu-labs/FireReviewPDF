# サードパーティソフトウェアのライセンス表記 (Third-Party Notices)

FireReviewPDF は以下のオープンソースソフトウェアを利用・同梱しています。各ソフトウェアの著作権およびライセンスは、それぞれの提供元に帰属します。

---

## 1. PyMuPDF (`fitz`)

- **用途**: PDF のレンダリング・解析・注釈合成エクスポート
- **ライセンス**: GNU Affero General Public License v3.0 (AGPL-3.0) または Artifex Software, Inc. の商用ライセンス
- **配布元 / リポジトリ**: https://github.com/pymupdf/PyMuPDF
- **詳細**: https://www.gnu.org/licenses/agpl-3.0.html

---

## 2. PySide6 (Qt for Python)

- **用途**: デスクトップ GUI フレームワーク
- **ライセンス**: GNU Lesser General Public License v3.0 (LGPL-3.0) または The Qt Company Ltd. の商用ライセンス
- **配布元 / 公式サイト**: https://wiki.qt.io/Qt_for_Python
- **詳細**: https://www.gnu.org/licenses/lgpl-3.0.html

> アプリ内の「ヘルプ → バージョン情報」ダイアログの「Qt について」ボタンからも、使用中の Qt バージョンおよびライセンス情報を確認できます。

---

## 3. QtAwesome (`qtawesome`)

- **用途**: ツールバー・メニュー等のアイコン表示
- **ライセンス**: MIT License (Copyright (c) 2015- Spyder Project Contributors)
- **配布元 / リポジトリ**: https://github.com/spyder-ide/qtawesome
- **同梱アイコンフォント**: QtAwesome が同梱する各アイコンフォント（Font Awesome 等）については、それぞれのライセンス（SIL Open Font License 1.1 / CC BY 4.0 / MIT License 等）が適用されます。詳細は QtAwesome パッケージ内のライセンス表記を参照してください。

---

## 4. PyInstaller（ビルドツール）

- **用途**: Windows 実行ファイル（`FireReviewPDF.exe`）のパッケージング
- **ライセンス**: GPLv2 (or later) with PyInstaller Bootloader Exception
- **配布元 / リポジトリ**: https://github.com/pyinstaller/pyinstaller

---

## ライセンス全文について

- **AGPL-3.0** の全文は本リポジトリ直下の [`LICENSE`](./LICENSE) を参照してください。
- 各ライブラリの最新かつ正確なライセンス条文・著作権表示は、それぞれの公式リポジトリおよびパッケージ内メタデータを参照してください。
