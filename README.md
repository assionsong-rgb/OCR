# OCR

PCB 客户资料的本地提取和核对工具。支持 PDF、图片、Excel、EML、文本 DAT、Gerber 和钻孔文件，支持 ZIP 批量处理。保留完整中文 JSON，按需预览，可导出精简交接包。

## 运行说明

Windows 下使用已配置依赖的 Python 环境启动根目录的启动测试页面.cmd。输出默认位于 local_test_data/output，可通过 local_test_server.py 的 --data-root 指定。仅监听本机。

OCR 需 PaddleOCR、PaddlePaddle、OpenCV、NumPy、Pillow 和本地 PP-OCRv6 medium 检测与识别模型。在页面选择包含两个解压模型目录的根目录。PDF 使用 pypdfium2，表格使用 xlrd 与 openpyxl。Gerber 依赖见 parameter_review/requirements-gerber.txt。

仓库仅包含代码、技术说明与合成样例。客户资料、输出、运行日志、模型与本机依赖须保留在受控环境。提取结果需人工核对。
