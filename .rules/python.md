# Python 开发规范

## 8. 代码风格与命名规范

### 8.1 基础风格

遵循 PEP 8，统一使用 Ruff 进行自动格式化和静态检查。

| 项目 | 规范 | 示例 |
| --- | --- | --- |
| 文件名 | snake_case | `model_validator.py` |
| 包名 | snake_case | `project_scanner` |
| 类名 | PascalCase | `ProjectScanner` |
| 函数名 | snake_case | `scan_project()` |
| 变量名 | snake_case | `project_root` |
| 常量 | UPPER_CASE | `DEFAULT_TIMEOUT` |
| 私有方法 | 单个下划线前缀 | `_parse_file()` |
| 缩进 | 4 个空格 | — |
| 行宽 | 以 88 字符为目标 | — |
| 文件编码 | UTF-8 | — |

### 8.2 类型注解

所有公共函数、公共方法和核心业务函数的参数及返回值都必须有类型注解。

不推荐的写法

```python
def scan(root, excludes):
    ...
```

推荐的写法

```python
def scan(root: Path, excludes: list[str]) -> list[Path]:
    ...
```

禁止为了消除类型检查错误而大面积使用 `Any` 或 `# type: ignore`。

## 9. 注释与文档规范

注释和文档应帮助维护者与后续 Agent 理解代码的设计意图。

### 9.1 强制说明范围

| 对象 | 是否必须 | 说明内容 |
| --- | --- | --- |
| Python 模块 | 必须 | 模块职责和边界 |
| 公共类 | 必须 | 类的职责和设计目的 |
| 公共函数 | 必须 | 功能、参数、返回值和异常 |
| 核心算法 | 必须 | 算法原理和假设条件 |
| 复杂业务规则 | 必须 | 规则依据和设计意图 |
| 文件修改操作 | 必须 | 副作用和影响范围 |
| 外部系统调用 | 必须 | 超时、异常和依赖 |
| 简单赋值 | 不需要 | 避免重复代码含义 |

### 9.2 Docstring 规范

推荐统一使用 Google 风格的 docstring，并按需使用 `Args`、`Returns` 和 `Raises` 段落。

```python
def validate_model(model_path: Path, rules: list[str]) -> ValidationResult:
    """按照指定规则验证 SysML 模型。

    此函数只读取模型文件。

    Args:
        model_path: 待验证的模型路径。
        rules: 需要执行的验证规则 ID。

    Returns:
        包含验证状态及问题列表的结果。

    Raises:
        FileNotFoundError: 模型文件不存在。
        ValidationError: 模型无法解析。
    """
    ...
```

### 9.3 注释设计原则

用注释解释设计原因和约束。修改代码时同步更新相关注释，使说明与实现一致。

不推荐的写法

```python
# 将文件列表排序。
files.sort()
```

推荐的写法

```python
# 固定文件处理顺序，保证相同输入生成稳定的报告。
files.sort()
```

## 10. 配置管理规范

集中管理业务规则和环境差异。以下 TOML 示例按扫描、执行和输出划分配置。

```toml
[scanner]
include = ["**/*.java", "**/*.py"]
exclude = ["**/.git/**", "**/target/**"]
max_file_size_mb = 10

[execution]
timeout_seconds = 60

[output]
format = "json"
encoding = "utf-8"
```

配置按以下优先级从高到低取值。

1. CLI 显式参数
2. 环境变量
3. 用户指定的配置文件
4. 工具默认配置
5. 代码内置默认值

加载配置时，必须校验值的类型、必填字段和非法参数。安全限制和授权要求不能通过普通配置覆盖。

禁止硬编码用户目录、API 密钥、数据库密码、项目绝对路径和机器特有配置。
