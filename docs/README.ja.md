# Hugging Face Studio

[English](../README.md) · [Deutsch](README.de.md) · [Türkçe](README.tr.md) · [简体中文](README.zh-CN.md) · [Español](README.es.md) · [Français](README.fr.md) · [Português (Brasil)](README.pt-BR.md) · 日本語 · [한국어](README.ko.md) · [Русский](README.ru.md) · [العربية](README.ar.md) · [हिन्दी](README.hi.md)

**やりたいことを伝えるだけ。あとはあなたのパソコンが作ります。**

賢いモデル（Claude、GPT、Gemini）が作業を計画してプロンプトを書き、お使いのハードウェアに合わせて選ばれた Hugging Face の小さなオープンモデルが、あなたのパソコン上で実行します。インストール後の操作はすべてアプリ内で行えます。

![Explore](images/explore.png)

## できること

- **作る：** 画像、動画、音楽、ナレーション、3D モデル
- **理解する：** 写真、録音、文書、表
- **組み合わせる：** 描く、切り抜く、3D にする。すべて一文で
- **探す：** ワンクリックで始まる 50 以上のフロー

## サンプル

https://github.com/user-attachments/assets/880a428b-753e-4738-94e3-ad1c8d012e8f

[Thunder Rider (MP3)](https://github.com/burakerenel/hugging-face-studio/raw/main/docs/demo/thunder-rider.mp3)

次の 2 文から AI が生成した曲です：

> Make a 2-minute original 80s heavy metal song with English lyrics about riding through a storm at night, with crunchy guitar riffs, pounding drums and a gritty, high male voice. Give it a huge catchy chorus and a screaming guitar solo.

## インストール

Python 3.11～3.14、Git、インターネット接続が必要です。

```bash
git clone https://github.com/burakerenel/hugging-face-studio.git
cd hugging-face-studio
python3 scripts/install.py        # Windows: py scripts\install.py
.venv/bin/hugging-face-studio        # Windows: .venv\Scripts\hugging-face-studio
```

インストーラーは `.venv` を作成し、NVIDIA の GPU が見つかると CUDA 版の PyTorch を選びます。Apple シリコンでは Metal を使います。それ以外は CPU で動作するため低速です。

## はじめかた

1. **Settings** でアカウントを接続します。ブラウザーでのログイン（Claude Console、ChatGPT、OpenRouter）または API キー（Gemini, Grok, Z.ai も可）を使えます。提供元で利用料金がかかる場合があります。 + Ollama, LM Studio.
2. **Create** にやりたいことを書くか、**Explore** から例を選びます。
3. **Start** を押します。必要なモデルは初回に自動でダウンロードされます。
4. **Processes** で進行を確認し、結果を保存します。

![Processes](images/process.png)

## 各ページ

- **Create：** 文字や音声で入力し、ファイルを添付し、賢いモデルを選ぶ
- **Explore：** 用意されたフローと、普段の言葉で書く自分のフロー
- **Processes：** 各ステップのプロンプト、モデル、結果
- **Personas：** 声とキャラクター。許可を得た声だけを複製してください
- **Knowledge：** 常に守ってほしい情報とルール
- **Models：** 作業ごとの標準モデル
- **Tokens：** 使用量と概算費用
- **Storage** と **System：** 空き容量の確保と負荷のリアルタイム表示

## さらに

### Hugging Face のすべてのモデル

**Hugging Face** ページでは、公開されているすべてのモデルを検索し、自分のコンピューターで動くものを推定メモリ量とともに確認できます。**I'm feeling lucky** は、動かせるモデルをランダムに選び、それで何かを作ります。

![Hugging Face のすべてのモデル](images/hugging-face.png)

![I'm feeling lucky](images/lucky.png)

### 複数のコンピューター

**Computers** ページでは、このコンピューターが考え、同じネットワーク内の他のコンピューターが作業します。もう一台にもアプリをインストールし、**Let this computer help others** をオンにして、表示されたコードをここに入力してください。誰が何をしているかが地図にリアルタイムで表示されます。名前を付けたり、作業の種類を割り当てたり、実行中のステップを中断して別のコンピューターでやり直したりできます。

![複数のコンピューター](images/cluster.png)

### Claude から使う

**Settings > Connect to Claude** で、アプリを MCP サーバーとして Claude Desktop や Claude Code に追加できます。Claude が計画し、ローカルモデルが作業します。オンにするまでは無効です。

## モデルの選び方

作業ごとに標準モデルは一つだけなので、同じ依頼にはいつも同じモデルが使われます。**Models** で変更できます。依頼の中で別のモデル名を書けば、そのモデルも使えます。

アプリは必要なメモリを測定し、お使いのパソコンで動くモデルだけを提示します。pickle ファイルやモデルリポジトリの独自コードは一切読み込みません。

## 保存場所

モデルはアプリのフォルダー内の `models/`、結果は `outputs/` に保存されます。環境変数 `HUGGING_FACE_STUDIO_HOME` で両方の場所を変更できます。**Storage** ページでは、長く使っていないモデルを削除できます。自動削除は有効にするまでオフです。

## プライバシー

接続した賢いモデルには、依頼内容、ハードウェアの概要、モデル一覧、選択した知識ベース、添付文書のテキスト、表の列名と先頭の数行、検出されたラベルと文字起こしが送られます。設定でオフにしない限り、写真や動画の小さなプレビューも送られます。元のメディアファイル全体とローカルモデルはパソコンから出ません。キーは macOS のキーチェーンまたは Windows の資格情報マネージャーに保存されます。

接続したコンピューターには、担当するステップのファイルとプロンプトだけが、ローカルネットワーク経由で暗号化して送られます。Claude との接続がオンの間、Claude は結果を読み取り、指定されたファイルを使用できます。

## 開発状況

初期バージョンです。16 GB の Apple M3 で動作を確認しています。インストールと起動は、NVIDIA GTX 1650 Ti（4 GB）を搭載した Windows 11 でも確認しています。インストーラーは CUDA 版の PyTorch を選びました。Windows と NVIDIA GPU での生成は未検証です。画面表示は英語とトルコ語です。複数のコンピューターでの動作は、現時点では 1 台の Mac 上の別々のプロセス間でのみ確認しています。

## ライセンス

Apache-2.0。モデルにはそれぞれ独自のライセンスがあるため、結果を使う前に確認してください。本プロジェクトは独立したコミュニティプロジェクトで、Hugging Face とは提携していません。

*この翻訳は AI で作成しました。修正を歓迎します。[英語版](../README.md)が正式な内容です。*
