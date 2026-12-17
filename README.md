# crashpad-build

为 macOS 和 Windows 应用提供 Crashpad SDK，包含客户端静态库、头文件、`crashpad_handler` 和 CMake 配置。

[Releases](https://github.com/lazyreno/crashpad-build/releases) · [问题反馈](https://github.com/lazyreno/crashpad-build/issues)

## 支持范围

| 平台 | 架构 | 构建类型 | 最低系统目标 |
|---|---|---|---|
| macOS | arm64、x64 | Release | macOS 11.0 |
| macOS 沙盒版 | arm64、x64 | Release | macOS 11.0 |
| Windows | arm64、x64 | Release、Debug | Windows 10 |

`x64` 表示 x86_64。SDK 共提供 8 种组合。macOS 沙盒版使用 `macos-sandbox` 归档名，客户端库和 handler 须来自同一包。Windows Release 使用 `/MD`，Debug 使用 `/MDd`，应与应用的运行库配置匹配。

## 获取 SDK

从 Releases 选择匹配应用平台、架构和构建类型的 ZIP，同时下载同名 `.sha256` 文件。SDK 版本以 Release 标签和 `manifest.json` 为准。

例如，Apple Silicon 的 Release 包为 `crashpad-sdk-macos-arm64-release.zip`。可在 macOS 上计算校验值：

```bash
shasum -a 256 crashpad-sdk-macos-arm64-release.zip
```

Windows 可使用 PowerShell：

```powershell
Get-FileHash .\crashpad-sdk-windows-x64-release.zip -Algorithm SHA256
```

将输出与对应 `.sha256` 文件的第一列比较，一致后解压。每个包包含：

| 路径 | 内容 |
|---|---|
| `include/` | Crashpad、mini_chromium 和构建生成的头文件 |
| `lib/` | 客户端静态库及相关链接库 |
| `bin/` | `crashpad_handler`，Windows 为 `.exe` |
| `cmake/` | CMake 包配置和 `Crashpad::Client` 目标 |
| `manifest.json` | SDK 版本、源码修订、目标平台及文件 SHA-256 |
| `licenses/` | 随包许可证 |

从 v20261217.2 起，发布索引和清单使用 schemaVersion 4。自动集成时请先锁定索引摘要，再依次核对 ZIP 的 `sha256`、清单的 `manifestSha256` 和清单 `files` 中的文件。先校验再加载 CMake 配置，复用解压缓存时也需检查清单及文件。

## 使用方法

将以下配置加入已有应用的 `CMakeLists.txt`，将 `my_app` 替换为实际目标名：

```cmake
find_package(Crashpad CONFIG REQUIRED)
target_link_libraries(my_app PRIVATE Crashpad::Client)
```

配置应用时，通过 `Crashpad_DIR` 指向已解压 SDK 的 `cmake` 目录。例如：

```bash
cmake -S . -B build \
  -DCrashpad_DIR="/path/to/crashpad-sdk-macos-arm64-release/cmake"
cmake --build build --config Release
```

应用打包时还需部署 `bin/crashpad_handler`（Windows 为 `crashpad_handler.exe`），并在 Crashpad 初始化时传入实际路径。CMake 目标负责链接客户端库，handler 的启动、数据库目录和上传配置由应用设置。

恢复未完成的报告交接时，用 `GetReportFileIDsForRecovery` 确认原件是否仍存在。普通待上传列表可能跳过锁定的报告。读取附件用 `ReadReportAttachment` 并指定字节上限，不会计入上传尝试。只有 `kNotFound` 表示确认缺失，枚举或读取失败时应保留报告。

Crashpad 上游许可文本随包保存在 `licenses/CRASHPAD-LICENSE`。
