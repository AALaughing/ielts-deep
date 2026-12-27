# IELTS Local：迁移到 Mac

这个包包含 Mac 可运行的程序源码、Mac 启动入口，以及从 Windows 当前用户数据生成的可恢复快照。

## 在 Mac 安装并恢复

1. 把整个 `迁移数据备份.zip` 所在文件夹复制到 Mac 并解压。
2. 在 Mac 安装 Python 3.11 或更新版本。进入 `IELTSLocal-Mac` 文件夹，在终端运行：

   ```bash
   bash setup-mac.sh
   bash start-mac.sh
   ```

   首次安装依赖需要网络。默认浏览器会打开考试系统。
3. 在系统的“设置”页面选择“恢复备份”，选择包内的 `迁移数据备份.zip`。恢复成功后，在终端按 `Ctrl+C` 停止服务，再运行 `bash start-mac.sh`。
4. 如果想用 Finder 双击启动，在终端先运行 `chmod +x setup-mac.command start-mac.command`，然后双击 `start-mac.command`。
5. `已导出的高亮` 文件夹保存了已有的 Markdown 复盘导出；可把其中的文件复制到 Mac 桌面的 `雅思错题` 文件夹。迁移后新的导出也会写到 Mac 桌面。

Mac 上的用户数据默认存放在 `~/Library/Application Support/IELTSLocal/`。Windows 的 `.venv` 不要复制过去，安装脚本会在 Mac 上建立新的环境。

## 本次快照范围

备份使用 SQLite 在线备份接口生成数据库快照，并包含全部题库素材目录；不会修改或删除 Windows 原数据。快照包含 24 个题库版本和 2 条考试记录（状态统计：`{"completed": 1, "running": 1}`）。如果快照时有正在进行的考试，它只包含当时已经保存到数据库的内容；迁移后离线期间不计考试时间，应用可能提示中断后继续。

## 版本说明

这是 Python 本地服务加浏览器的 Mac 运行版，不是已签名的 `.app` 安装包。迁移包由 Windows 环境生成；Mac 首次安装会在 Mac 上创建自己的依赖环境。
