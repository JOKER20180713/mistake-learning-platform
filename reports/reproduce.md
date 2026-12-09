# 复跑与证据定位

固定证据版本：PR head `622317dca2ea82c451c403ef3f5fd595f3817940`；GitHub PR合并引用 `50f8a1831ed978f18bed190aa76769cb8693e290`。本报告统计来自https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832，全部job及汇总check均为success；性能目标为20并发，80并发为边界探测。

最准确的复跑：打开https://github.com/JOKER20180713/mistake-learning-platform/actions/runs/48336419832，选择需要的job后Re-run jobs；需要Actions写权限。它会使用同一工作流与提交，不使用本机数据库。最新修复另走PR #114的新一次Checks。

本机复现环境：Python3.12、Node22、Git、make；在新的仓库副本根目录执行，测试只用合成数据：

```sh
git checkout 622317dca2ea82c451c403ef3f5fd595f3817940
python -m pip install -r requirements.txt -r requirements-check.txt -r requirements-portal.txt
python -m playwright install chromium
npm ci --ignore-scripts
npm run build
python scripts/setup_local_assets.py --source node_modules/mathjax-full/es5
make check
make check-security
python scripts/e2e_demo.py --ci
python scripts/bench_matrix.py
```

Windows缺少make时：`python scripts/setup_check_make.py`，随后用`./.work/tools/make.exe check`或直接`python scripts/check.py all`。本机命令用于复现，课程报告结论仍以GitHub运行链接为准。

完整门户准备与登录验收见.github/workflows/portal-runtime.yml、scripts/init_portal_demo.py和scripts/verify_portal.py，由GitHub提供PostgreSQL17和临时合成凭据。
