"""命令行入口：GUI、无界面运行、配置校验、代理检测。"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from . import APP_NAME, __version__
from .core.combos import load_combos
from .core.compat import install_asyncio_policy
from .core.config import ConfigError, load_config
from .core.custom_methods import CustomMethodStore
from .core.engine import CheckEngine, EngineError, EngineSettings
from .core.http_client import check_proxy
from .core.models import Proxy
from .core.proxies import fetch_text, load_proxies, parse_proxy_lines
from .core.storage import ResultStore
from .core.util import human_duration, iso_now
from .paths import CUSTOM_METHODS_PATH, DEFAULT_DB_PATH


def _configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    install_asyncio_policy()
    try:
        CustomMethodStore(CUSTOM_METHODS_PATH).load()
    except Exception:
        pass
    parser = argparse.ArgumentParser(prog="obpy", description=f"{APP_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command")

    gui = sub.add_parser("gui", help="启动图形界面")
    gui.set_defaults(func=_cmd_gui)

    run = sub.add_parser("run", help="无界面运行配置")
    run.add_argument("-c", "--config", required=True, help="配置文件 (.yaml/.json)")
    run.add_argument("-f", "--combos", required=True, help="账号文件 user:pass")
    run.add_argument("-p", "--proxies", help="代理文件")
    run.add_argument("--proxy-url", help="代理列表 URL")
    run.add_argument("--no-proxy", action="store_true", help="强制直连")
    run.add_argument("--concurrency", type=int, default=20, help="并发数（默认 20）")
    run.add_argument("--strategy", default="round_robin",
                     choices=["round_robin", "random", "sticky", "least_used", "least_fail"])
    run.add_argument("--retries", type=int, default=1, help="网络失败重试次数")
    run.add_argument("--rate-limit", type=float, default=0, help="全局每秒请求数，0 不限制")
    run.add_argument("--delay-min", type=float, default=0)
    run.add_argument("--delay-max", type=float, default=0)
    run.add_argument("--timeout", type=float, default=None, help="覆盖配置里的请求超时")
    run.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite 结果库路径")
    run.add_argument("--save-invalid", action="store_true", help="同时保存无效/错误结果")
    run.add_argument("--stop-on-hit", action="store_true", help="命中付费账号后停止")
    run.add_argument("--limit", type=int, default=0, help="最多检测多少个账号")
    run.add_argument("--output", help="结束后导出 CSV 路径")
    run.add_argument("--output-txt", help="结束后导出付费账号 TXT 路径")
    run.add_argument("-q", "--quiet", action="store_true", help="只输出结果和最终统计")
    run.set_defaults(func=_cmd_run)

    validate = sub.add_parser("validate", help="校验配置文件")
    validate.add_argument("-c", "--config", required=True)
    validate.set_defaults(func=_cmd_validate)

    proxy_check = sub.add_parser("proxy-check", help="检测代理连通性")
    proxy_check.add_argument("-p", "--proxies", help="代理文件")
    proxy_check.add_argument("--url", help="列表 URL")
    proxy_check.add_argument("--check-url", default="https://api.ipify.org?format=json")
    proxy_check.add_argument("--timeout", type=float, default=15)
    proxy_check.add_argument("--concurrency", type=int, default=20)
    proxy_check.set_defaults(func=_cmd_proxy_check)

    sub.add_parser("version", help="显示版本").set_defaults(func=_cmd_version)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        args = parser.parse_args(["gui"])
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\n已取消")
        return 130
    except (ConfigError, EngineError, FileNotFoundError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2


def _cmd_gui(args: argparse.Namespace) -> int:
    from .ui.app import run_gui

    return run_gui()


def _cmd_validate(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    print(config.to_summary())
    print("\n配置校验通过。")
    return 0


def _cmd_version(args: argparse.Namespace) -> int:
    print(f"{APP_NAME} {__version__}")
    return 0


def _collect_proxies(args: argparse.Namespace) -> list[Proxy]:
    proxies: list[Proxy] = []
    if args.proxies:
        result = load_proxies(args.proxies)
        proxies.extend(result.proxies)
        for error in result.errors[:5]:
            print(f"代理解析警告: {error}", file=sys.stderr)
    if args.proxy_url:
        text = fetch_text(args.proxy_url)
        result = parse_proxy_lines(text)
        proxies.extend(result.proxies)
        for error in result.errors[:5]:
            print(f"代理解析警告: {error}", file=sys.stderr)
    # 去重
    seen = set()
    unique = []
    for proxy in proxies:
        if proxy.key in seen:
            continue
        seen.add(proxy.key)
        unique.append(proxy)
    return unique


def _cmd_run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    if args.timeout:
        config.defaults["timeout"] = args.timeout
    combo_result = load_combos(args.combos, max_combos=max(0, args.limit))
    if not combo_result.combos:
        print("错误: 账号文件里没有有效 combo", file=sys.stderr)
        return 2
    proxies = _collect_proxies(args)
    use_proxy = bool(proxies) and not args.no_proxy
    if args.no_proxy:
        proxies = []

    print(f"{APP_NAME} {__version__}  |  {iso_now()}")
    print(f"配置: {config.name} ({config.sha256[:12]})")
    print(f"账号: {len(combo_result.combos)} 个"
          f"（重复 {combo_result.duplicates}，非法 {combo_result.invalid}）")
    print(f"代理: {'启用 ' + str(len(proxies)) + ' 个' if use_proxy else '关闭（直连）'}")
    print(f"并发: {args.concurrency}  重试: {args.retries}  限速: {args.rate_limit or '不限'}")
    print("-" * 72)

    storage = ResultStore(args.db)
    settings = EngineSettings(
        concurrency=max(1, args.concurrency),
        use_proxy=use_proxy,
        proxy_strategy=args.strategy,
        retries=max(0, args.retries),
        retry_delay=max(0.0, config.defaults.get("retry_delay", 1.0)),
        rate_limit=max(0.0, args.rate_limit),
        delay_min=max(0.0, args.delay_min),
        delay_max=max(0.0, args.delay_max),
        stop_on_hit=args.stop_on_hit,
        save_invalid=args.save_invalid,
    )

    last_stats = {"done": 0}

    def on_result(result: dict) -> None:
        print(f"[{result['status']:<7}] {result['username']}:***  |  {result['label']}  |  {result['reason']}")

    def on_stats(stats: dict) -> None:
        if args.quiet:
            return
        last_stats.update(stats)
        line = (f"\r进度 {stats['done']}/{stats['total']}  付费 {stats['paid']}  "
                f"免费 {stats['free']}  无效 {stats['invalid']}  错误 {stats['error']}  "
                f"{stats['cpm']:.0f}/min")
        print(line.ljust(100), end="", flush=True)

    def on_log(message: str) -> None:
        if not args.quiet:
            print(f"\r{message}".ljust(100))

    engine = CheckEngine(
        config,
        combo_result.combos,
        proxies,
        settings,
        storage=storage,
        on_result=on_result,
        on_stats=on_stats,
        on_log=on_log,
    )
    started = time.perf_counter()
    try:
        summary = asyncio.run(engine.run())
    finally:
        storage.flush()
    elapsed = time.perf_counter() - started
    print("\n" + "-" * 72)
    print(f"完成: {summary['done']}/{summary['total']}  付费 {summary['paid']}  "
          f"免费 {summary['free']}  无效 {summary['invalid']}  错误 {summary['error']}")
    print(f"耗时: {human_duration(elapsed)}  平均: {summary.get('cpm', 0):.0f}/min  "
          f"结果库: {args.db}（本次写入 {storage.written}）")
    if args.output:
        count = storage.export_csv(args.output, status="all")
        print(f"已导出 CSV: {args.output} ({count} 行)")
    if args.output_txt:
        count = storage.export_txt(args.output_txt, status="paid")
        print(f"已导出付费 TXT: {args.output_txt} ({count} 行)")
    storage.close()
    return 0


def _cmd_proxy_check(args: argparse.Namespace) -> int:
    proxies: list[Proxy] = []
    if args.proxies:
        proxies.extend(load_proxies(args.proxies).proxies)
    if args.url:
        proxies.extend(parse_proxy_lines(fetch_text(args.url)).proxies)
    seen = set()
    unique = []
    for proxy in proxies:
        if proxy.key in seen:
            continue
        seen.add(proxy.key)
        unique.append(proxy)
    if not unique:
        print("没有代理可检测", file=sys.stderr)
        return 2

    async def run() -> None:
        semaphore = asyncio.Semaphore(max(1, args.concurrency))
        alive = 0

        async def one(proxy: Proxy) -> None:
            nonlocal alive
            async with semaphore:
                result = await check_proxy(proxy, args.check_url, args.timeout)
                if result["ok"]:
                    alive += 1
                status = "OK " if result["ok"] else "FAIL"
                print(f"[{status}] {proxy.masked:<45} {result['latency_ms']:>5}ms  "
                      f"{result['ip'] or result['error'][:80]}")

        await asyncio.gather(*(one(proxy) for proxy in unique))
        print(f"\n可用 {alive}/{len(unique)}")

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
