# gamesrv — ゲームサーバー一括管理

Satisfactory / Minecraft / Rust / ARK: Survival Evolved / FiveM と、その他の Steam ゲームを
1 つのコマンドで導入・起動・監視・更新・バックアップする。
対象は Ubuntu Server 24.04（x86_64）。Python 標準ライブラリだけで動く。

## 導入

```
cd game-servers
sudo ./gamesrv setup          # コマンド・専用ユーザー・監視/バックアップのタイマーを作成
sudo gamesrv config           # /etc/gamesrv/servers.toml を編集
sudo gamesrv install minecraft
sudo gamesrv start minecraft
sudo gamesrv firewall minecraft   # ufw で公開ポートを許可（ルーターの転送は別途）
```

Minecraft は EULA に同意したうえで `eula = true` にする必要がある。

## 使い方

引数なしの `sudo gamesrv` で番号選択のメニューが開く。

| コマンド | 内容 |
|---|---|
| `status` | 状態・人数・メモリ・稼働時間の一覧 |
| `start` / `stop` / `restart <名前\|all>` | 起動・停止・再起動 |
| `enable` / `disable <名前>` | OS 起動時の自動起動 |
| `update <名前\|all>` | 停止 → バックアップ → 更新 → 再開 |
| `backup [名前]` | バックアップ（毎日 4:30 にも自動実行） |
| `logs <名前>` | ログを追尾 |
| `rcon <名前> <命令>` | 管理コマンド送信（Minecraft / Rust / ARK） |

## 既存の Satisfactory / FiveM

`setup` は稼働中の Satisfactory / FiveM を動かしている systemd サービスを探し、`unit = "..."` として取り込む。
ファイルやサービス定義は変更しない。

- 既存の監視スクリプトと衝突しないよう、自動再起動は既定でオフ（通知のみ）。
  gamesrv に任せるなら、既存の監視を止めてから `auto_restart = true` にする。
- バックアップするには `backup_paths` にセーブの場所を書く。
- 更新は従来の方法で行う。
- tmux や screen で直接動かしている場合は取り込めない。先に systemd サービス化する。

## 監視

1 分ごとに確認する。クラッシュ時は systemd が再起動し（10 分に 5 回まで）、
プロセスは生きているのに 3 回続けて応答がなければ gamesrv が再起動する（1 時間に 3 回まで）。
起動してから一度も応答していない間は、マップ生成などの起動処理中とみなして再起動しない。
`discord_webhook` を設定すると異常と復旧を Discord に通知する。

## 注意

- **メモリ**: 16GB では Rust・ARK・Satisfactory の同時起動は厳しい。
  空きが目安を下回ると起動を中止する（`--force` で無視、目安は `ram_gb` で変更）。
- **ポート**: ARK の既定は Satisfactory の 7777 と重なるため 7787 にしてある。
- **RCON** と txAdmin のポートはインターネットに公開しないこと。`firewall` は開放しない。
- **ARK: Survival Ascended** は Linux 版サーバーがないため対象外。
- RCON パスワードはプロセスの引数に含まれる（Rust / ARK）。他人と共用する PC では注意。

復元は、対象を停止してから次を実行する（同名ファイルは上書きされる）:

```
sudo tar xzf /var/backups/gamesrv/<名前>/<ファイル>.tar.gz -C /
```

テスト: `python3 -m unittest test_gamesrv.py`
