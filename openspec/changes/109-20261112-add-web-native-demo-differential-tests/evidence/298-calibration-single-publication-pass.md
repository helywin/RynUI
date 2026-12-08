# 校准阈值从已核验的采集一次生成

- 校准发布先冻结实际采集及 manifest，再从磁盘校验源文件、工具、字体、采集哈希、独立控制、清屏和 fence。发布阈值与逐试验结果由同一次求值生成。独立的 `run` 仍从原始采集重算阈值，遇到更改的 profile 度量时拒绝继续。
- Windows MSVC Release、D3D12/DXIL、Chromium 141、实际 DPR 1.5、七个锁定字体。旧发布流程在 `2545b31d` 冻结 manifest 到生成 profile 用时 642.660 秒。对同一组 659 个原始制品用新流程校验及回放用时 325.454 秒。16 个阈值行与 38 份逐试验结果完全相等，其中训练和留出各 5 次重复加 1 次独立重启，26 个负试验均维持检出。时间只覆盖发布前的校验与求值。
- `python -B -m pytest -q tests/demo_differential_calibration_tests.py tests/demo_differential_calibration_evidence_tests.py tests/demo_differential_runner_comparison_tests.py tests/demo_differential_layered_tests.py` 在 Windows 通过 140 个测试和 61 个子测试。包含 DPR 1/1.25/1.5/2 的数学输入、噪声或负例不可分离、留出超出训练阈值、任意 mask 和已保存阈值被改写。其他 DPR 的原生采集与完整 warm run 预算仍需实测。
