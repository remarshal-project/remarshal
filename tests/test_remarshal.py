#! /usr/bin/env python3
# Remarshal, a utility to convert between serialization formats.
# Copyright (c) 2026 D. Bohdan
# License: MIT

from __future__ import annotations

import datetime
import errno
import functools
import inspect
import re
import secrets
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import cbor2  # type: ignore
import pytest

import remarshal
from remarshal.document import (
    TaggedValue,
    envelopes_to_tags,
    reject_special_keys,
    tags_to_envelopes,
    validate_value_count,
)
from remarshal.main import (
    Defaults,
    FormatOptions,
    YAMLStyle,
    _argv0_to_format,
    _parse_command_line,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TEST_PATH = Path(__file__).resolve().parent


def data_file_path(filename: str) -> str:
    path_list = []
    if re.match(r"example\.(json|msgpack|py|toml|yaml|cbor)$", filename):
        path_list.append("..")
    path_list.append(filename)
    return str(TEST_PATH.joinpath(*path_list))


def read_file(filename: str) -> bytes:
    with Path(data_file_path(filename)).open("rb") as f:
        return f.read()


def run(*argv: str) -> None:
    # The `list()` call is to satisfy the type checker.
    args_d = vars(_parse_command_line(list(argv)))
    sig = inspect.signature(remarshal.remarshal)
    re_args = {param: args_d[param] for param in sig.parameters if param in args_d}

    remarshal.remarshal(**re_args)


def assert_cbor_same(output: bytes, reference: bytes) -> None:
    # To date, Python's CBOR libraries don't support encoding to
    # canonical-form CBOR, so we have to parse and deep-compare.
    output_dec = cbor2.loads(output)
    reference_dec = cbor2.loads(reference)
    assert output_dec == reference_dec


def sorted_dict(pairs: Sequence[tuple[Any, Any]]) -> Mapping[Any, Any]:
    return dict(sorted(pairs))


def toml_signature(data: bytes | str) -> list[str]:
    """Return a lossy representation of TOML example data for comparison."""

    def strip_more(line: str) -> str:
        return re.sub(r" *#.*$", "", line.strip()).replace(" ", "")

    def sig_lines(lst: Sequence[str]) -> list[str]:
        def should_drop(line: str) -> bool:
            return (
                line.startswith("#")
                or line in ("", "]")
                or bool(re.match(r'^".*",?$', line))
                or bool(re.match(r"^hosts", line))
            )

        return sorted(
            [strip_more(line) for line in lst if not should_drop(strip_more(line))]
        )

    str_data = data if isinstance(data, str) else bytes(data).decode("utf-8")

    return sig_lines(str_data.split("\n"))


output_file = None


def _convert_and_read(  # noqa: PLR0913
    input_filename: str,
    input_format: str,
    output_format: str,
    *,
    expand_aliases: bool = False,
    indent: int | None = None,
    multiline_threshold: int = Defaults.MULTILINE_THRESHOLD,
    output_filename: str,
    sort_keys: bool = False,
    stringify: bool = False,
    transform: Callable[[remarshal.Document], remarshal.Document] | None = None,
    unwrap: str | None = None,
    width: int = Defaults.WIDTH,
    wrap: str | None = None,
    yaml_style: YAMLStyle = Defaults.YAML_STYLE,
    yaml_style_newline: YAMLStyle | None = None,
    options: FormatOptions | None = None,
) -> bytes:
    options = remarshal.format_options(
        output_format,
        expand_aliases=expand_aliases,
        indent=indent,
        multiline_threshold=multiline_threshold,
        sort_keys=sort_keys,
        stringify=stringify,
        width=width,
        yaml_style=yaml_style,
        yaml_style_newline=yaml_style_newline,
    )

    remarshal.remarshal(
        input_format,
        output_format,
        data_file_path(input_filename),
        output_filename,
        options=options,
        transform=transform,
        unwrap=unwrap,
        wrap=wrap,
    )

    return read_file(output_filename)


@pytest.fixture
def convert_and_read(tmp_path):
    return functools.partial(
        _convert_and_read, output_filename=str(tmp_path / secrets.token_hex(16))
    )


def patch_date(x: Any) -> Any:
    x["owner"]["dob"] = datetime.datetime(
        1979, 5, 27, 7, 32, 0, 0, datetime.timezone.utc
    )

    return x


class TestRemarshal:
    def test_cbor2cbor(self, convert_and_read) -> None:
        output = convert_and_read("example.cbor", "cbor", "cbor")
        reference = read_file("example.cbor")
        assert_cbor_same(output, reference)

    def test_json2json(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.json",
            "json",
            "json",
            indent=Defaults.JSON_INDENT,
        )
        reference = read_file("example.json")
        assert output == reference

    def test_msgpack2msgpack(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.msgpack",
            "msgpack",
            "msgpack",
            sort_keys=False,
        )
        reference = read_file("example.msgpack")
        assert output == reference

    def test_toml2toml(self, convert_and_read) -> None:
        output = convert_and_read("example.toml", "toml", "toml")
        reference = read_file("example.toml")
        assert toml_signature(output) == toml_signature(reference)

    def test_yaml2yaml(self, convert_and_read) -> None:
        output = convert_and_read("example.yaml", "yaml", "yaml")
        reference = read_file("example.yaml")
        assert output == reference

    def test_yaml2yaml_expand_aliases(self, convert_and_read) -> None:
        output = convert_and_read("alias.yaml", "yaml", "yaml", expand_aliases=True)
        reference = read_file("alias-expanded.yaml")
        assert output == reference

    def test_json2cbor(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.json",
            "json",
            "msgpack",
            transform=patch_date,
        )
        reference = read_file("example.msgpack")
        assert output == reference

    def test_json2python(self, convert_and_read) -> None:
        def patch(x: Any) -> Any:
            x["owner"]["dob"] = datetime.datetime(
                1979, 5, 27, 7, 32, tzinfo=datetime.timezone.utc
            )
            return x

        output = convert_and_read(
            "example.json",
            "json",
            "python",
            indent=Defaults.PYTHON_INDENT,
            transform=patch,
        )
        reference = read_file("example.py")
        assert output == reference

    def test_json2toml(self, convert_and_read) -> None:
        output = convert_and_read("example.json", "json", "toml").decode("utf-8")
        reference = read_file("example.toml").decode("utf-8")
        output_sig = toml_signature(output)
        # The date in 'example.json' is a string.
        reference_sig = toml_signature(
            reference.replace("1979-05-27T07:32:00Z", '"1979-05-27T07:32:00+00:00"')
        )
        assert output_sig == reference_sig

    def test_json2toml_multiline_default(self, convert_and_read) -> None:
        output = convert_and_read("multiline.json", "json", "toml")
        reference = read_file("multiline.toml")
        assert output == reference

    def test_json2toml_multiline_3(self, convert_and_read) -> None:
        output = convert_and_read(
            "multiline.json", "json", "toml", multiline_threshold=3
        )
        reference = read_file("multiline-3.toml")
        assert output == reference

    def test_json2toml_multiline_5(self, convert_and_read) -> None:
        output = convert_and_read(
            "multiline.json", "json", "toml", multiline_threshold=5
        )
        reference = read_file("multiline-5.toml")
        assert output == reference

    def test_json2yaml(self, convert_and_read) -> None:
        output = convert_and_read("example.json", "json", "yaml").decode("utf-8")
        reference = read_file("example.yaml").decode("utf-8")
        # The date in 'example.json' is a string.
        reference_patched = reference.replace(
            "1979-05-27 07:32:00+00:00", "'1979-05-27T07:32:00+00:00'"
        )
        assert output == reference_patched

    def test_msgpack2cbor(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.msgpack",
            "msgpack",
            "cbor",
        )
        reference = read_file("example.cbor")
        assert_cbor_same(output, reference)

    def test_msgpack2json(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.msgpack",
            "msgpack",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("example.json")
        assert output == reference

    def test_msgpack2python(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.msgpack", "msgpack", "python", indent=Defaults.PYTHON_INDENT
        )
        reference = read_file("example.py")
        assert output == reference

    def test_msgpack2toml(self, convert_and_read) -> None:
        output = convert_and_read("example.msgpack", "msgpack", "toml")
        reference = read_file("example.toml")
        assert toml_signature(output) == toml_signature(reference)

    def test_msgpack2yaml(self, convert_and_read) -> None:
        output = convert_and_read("example.msgpack", "msgpack", "yaml")
        reference = read_file("example.yaml")
        assert output == reference

    def test_toml2cbor(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.toml",
            "toml",
            "cbor",
        )
        reference = read_file("example.cbor")
        assert_cbor_same(output, reference)

    def test_toml2json(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.toml",
            "toml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("example.json")
        assert output == reference

    def test_toml2msgpack(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.toml",
            "toml",
            "msgpack",
        )
        reference = read_file("example.msgpack")
        assert output == reference

    def test_toml2python(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.toml",
            "toml",
            "python",
            indent=Defaults.PYTHON_INDENT,
        )
        reference = read_file("example.py")
        assert output == reference

    def test_toml2yaml(self, convert_and_read) -> None:
        output = convert_and_read("example.toml", "toml", "yaml")
        reference = read_file("example.yaml")
        assert output == reference

    def test_yaml2cbor(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.yaml",
            "yaml",
            "cbor",
        )
        reference = read_file("example.cbor")
        assert_cbor_same(output, reference)

    def test_yaml2json(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.yaml",
            "yaml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("example.json")
        assert output == reference

    def test_yaml2msgpack(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.yaml",
            "yaml",
            "msgpack",
        )
        reference = read_file("example.msgpack")
        assert output == reference

    def test_yaml2python(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.yaml",
            "yaml",
            "python",
            indent=Defaults.PYTHON_INDENT,
            transform=patch_date,
        )
        reference = read_file("example.py")
        assert output == reference

    def test_yaml2toml(self, convert_and_read) -> None:
        output = convert_and_read("example.yaml", "yaml", "toml")
        reference = read_file("example.toml")
        assert toml_signature(output) == toml_signature(reference)

    def test_cbor2json(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.cbor",
            "cbor",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("example.json")
        assert output == reference

    def test_cbor2msgpack(self, convert_and_read) -> None:
        output = convert_and_read(
            "example.cbor",
            "cbor",
            "msgpack",
        )
        reference = read_file("example.msgpack")
        assert output == reference

    def test_cbor2toml(self, convert_and_read) -> None:
        output = convert_and_read("example.cbor", "cbor", "toml")
        reference = read_file("example.toml")
        output_sig = toml_signature(output)
        reference_sig = toml_signature(reference)
        assert output_sig == reference_sig

    def test_cbor2yaml(self, convert_and_read) -> None:
        output = convert_and_read("example.cbor", "cbor", "yaml")
        reference = read_file("example.yaml")
        assert output == reference

    def test_missing_wrap(self, convert_and_read) -> None:
        with pytest.raises(TypeError):
            convert_and_read("array.json", "json", "toml")

    def test_wrap(self, convert_and_read) -> None:
        output = convert_and_read("array.json", "json", "toml", wrap="data")
        reference = read_file("array.toml")
        assert output == reference

    def test_unwrap(self, convert_and_read) -> None:
        output = convert_and_read("array.toml", "toml", "json", unwrap="data")
        reference = read_file("array.json")
        assert output == reference

    def test_same_input_and_output(self, tmp_path) -> None:
        path = tmp_path / "data.json"
        path.write_bytes(b'{"answer": 42}')

        remarshal.remarshal("json", "json", path, path)

        expected = b'{"answer":42}\n'
        assert path.read_bytes() == expected

    def test_encoding_error_preserves_output(self, tmp_path) -> None:
        output = tmp_path / "data.toml"
        original = b"answer = 42\n"
        output.write_bytes(original)

        with pytest.raises(TypeError, match="cannot be encoded as TOML"):
            remarshal.remarshal("json", "toml", data_file_path("array.json"), output)

        assert output.read_bytes() == original

    def test_malformed_json(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("garbage", "json", "yaml")

    def test_malformed_toml(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("garbage", "toml", "yaml")

    def test_malformed_yaml(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("garbage", "yaml", "json")

    def test_binary_to_json(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("bin.msgpack", "msgpack", "json")
        with pytest.raises(ValueError):
            convert_and_read("bin.yml", "yaml", "json")

    def test_binary_to_cbor(self, convert_and_read) -> None:
        convert_and_read("bin.msgpack", "msgpack", "cbor")

    def test_binary_to_msgpack(self, convert_and_read) -> None:
        convert_and_read("bin.yml", "yaml", "msgpack")

    def test_binary_to_toml(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("bin.msgpack", "msgpack", "toml")
        with pytest.raises(ValueError):
            convert_and_read("bin.yml", "yaml", "toml")

    def test_binary_to_yaml(self, convert_and_read) -> None:
        convert_and_read("bin.msgpack", "msgpack", "yaml")

    def test_yaml_1_1_features(self, convert_and_read) -> None:
        output = convert_and_read("yaml-1.1-features.yaml", "yaml-1.1", "json")
        reference = read_file("yaml-1.1-features.json")
        assert output == reference

    def test_yaml_1_1_features_in_1_2(self, convert_and_read) -> None:
        output = convert_and_read("yaml-1.1-features.yaml", "yaml-1.2", "json")
        reference = read_file("yaml-1.1-features-as-1.2.json")
        assert output == reference

    def test_yaml_1_1_features_to_1_2(self, convert_and_read) -> None:
        output = convert_and_read("yaml-1.1-features.yaml", "yaml-1.1", "yaml-1.2")
        reference = read_file("yaml-1.1-features-to-1.2.yaml")
        assert output == reference

    def test_yaml_null(self, convert_and_read) -> None:
        output = convert_and_read("null.json", "json", "yaml")
        reference = read_file("null.yaml")
        assert output == reference

    def test_yaml_style_default(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml")
        reference = read_file("long-line-default.yaml")
        assert output == reference

    def test_yaml_style_single_quote(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", yaml_style="'")
        reference = read_file("long-line-single-quote.yaml")
        assert output == reference

    def test_yaml_style_double_quote(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", yaml_style='"')
        reference = read_file("long-line-double-quote.yaml")
        assert output == reference

    def test_yaml_style_pipe(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", yaml_style="|")
        reference = read_file("long-line-pipe.yaml")
        assert output == reference

    def test_yaml_style_gt(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", yaml_style=">")
        reference = read_file("long-line-gt.yaml")
        assert output == reference

    def test_yaml_style_newline_default(self, convert_and_read) -> None:
        output = convert_and_read("newline.json", "json", "yaml", yaml_style="'")
        reference = read_file("newline-default.yaml")
        assert output == reference

    def test_yaml_style_newline_empty(self, convert_and_read) -> None:
        output = convert_and_read(
            "newline.json", "json", "yaml", yaml_style="'", yaml_style_newline=""
        )
        reference = read_file("newline-empty.yaml")
        assert output == reference

    def test_yaml_style_newline_single_quote(self, convert_and_read) -> None:
        output = convert_and_read(
            "newline.json", "json", "yaml", yaml_style="'", yaml_style_newline="'"
        )
        reference = read_file("newline-single-quote.yaml")
        assert output == reference

    def test_yaml_style_newline_double_quote(self, convert_and_read) -> None:
        output = convert_and_read(
            "newline.json", "json", "yaml", yaml_style="'", yaml_style_newline='"'
        )
        reference = read_file("newline-double-quote.yaml")
        assert output == reference

    def test_yaml_style_newline_pipe(self, convert_and_read) -> None:
        output = convert_and_read(
            "newline.json", "json", "yaml", yaml_style="'", yaml_style_newline="|"
        )
        reference = read_file("newline-pipe.yaml")
        assert output == reference

    def test_yaml_style_newline_gt(self, convert_and_read) -> None:
        output = convert_and_read(
            "newline.json", "json", "yaml", yaml_style="'", yaml_style_newline=">"
        )
        reference = read_file("newline-gt.yaml")
        assert output == reference

    def test_argv0_to_format(self) -> None:
        def test_format_string(s: str) -> None:
            for from_str in "json", "toml", "yaml":
                for to_str in "json", "toml", "yaml":
                    from_parsed, to_parsed = _argv0_to_format(
                        s.format(from_str, to_str)
                    )
                    assert (from_parsed, to_parsed) == (from_str, to_str)

        test_format_string("{0}2{1}")
        test_format_string("{0}2{1}.exe")
        test_format_string("{0}2{1}-script.py")

    def test_format_detection(self) -> None:
        ext_to_fmt = {
            "json": "json",
            "toml": "toml",
            "yaml": "yaml",
            "yml": "yaml",
        }

        for from_ext, from_ext_fmt in ext_to_fmt.items():
            for to_ext, to_ext_fmt in ext_to_fmt.items():
                args = _parse_command_line(
                    [sys.argv[0], "input." + from_ext, "output." + to_ext]
                )

                assert args.input_format == from_ext_fmt
                assert args.output_format == to_ext_fmt

    def test_format_detection_failure_input_stdin(self) -> None:
        with pytest.raises(SystemExit) as cm:
            _parse_command_line([sys.argv[0], "-"])
        assert cm.value.code == 2

    def test_format_detection_failure_input_txt(self) -> None:
        with pytest.raises(SystemExit) as cm:
            _parse_command_line([sys.argv[0], "input.txt"])
        assert cm.value.code == 2

    def test_format_detection_failure_output_txt(self) -> None:
        with pytest.raises(SystemExit) as cm:
            _parse_command_line([sys.argv[0], "input.json", "output.txt"])
        assert cm.value.code == 2

    def test_expand_aliases_flags(self) -> None:
        # The primary flag and its hidden backward-compatible alias must set
        # the same option.
        for flag in ("--yaml-expand-aliases", "--expand-aliases"):
            args = _parse_command_line([sys.argv[0], flag, "input.yaml", "output.yaml"])
            assert args.expand_aliases is True

        args = _parse_command_line([sys.argv[0], "input.yaml", "output.yaml"])
        assert args.expand_aliases is False

    def test_preserve_key_order_flag_does_not_consume_next_arg(self) -> None:
        # -p/--preserve-key-order is a hidden no-op kept for backward
        # compatibility; it must not swallow the following positional arg.
        for flag in ("-p", "--preserve-key-order"):
            args = _parse_command_line([sys.argv[0], flag, "input.json", "output.toml"])
            assert args.preserve_key_order is True
            assert args.input == "input.json"
            assert args.output == "output.toml"

    def test_run_no_args(self) -> None:
        with pytest.raises(SystemExit) as cm:
            run(sys.argv[0])
        assert cm.value.code == 2

    def test_run_help(self) -> None:
        with pytest.raises(SystemExit) as cm:
            run(sys.argv[0], "--help")
        assert cm.value.code == 0

    def test_run_no_input_file(self) -> None:
        argv = [
            sys.argv[0],
            "--from",
            "json",
            "--to",
            "json",
            "fake-input-file-that-almost-certainly-doesnt-exist-2382",
        ]
        with pytest.raises(IOError) as cm:
            run(*argv)
        assert cm.value.errno == errno.ENOENT

    def test_run_no_output_dir(self) -> None:
        argv = [
            sys.argv[0],
            "-if",
            "json",
            "-of",
            "json",
            "-o",
            "this_path/almost-certainly/doesnt-exist-5836",
            data_file_path("example.json"),
        ]
        with pytest.raises(IOError) as cm:
            run(*argv)
        assert cm.value.errno == errno.ENOENT

    def test_run_no_output_format(self) -> None:
        with pytest.raises(SystemExit) as cm:
            run(sys.argv[0], data_file_path("array.toml"))
        assert cm.value.code == 2

    def test_run_short_commands(self) -> None:
        for output_format in ["cbor", "json", "msgpack", "toml", "yaml"]:
            run(
                f"json2{output_format}",
                "-i",
                data_file_path("example.json"),
            )

    def test_ordered_simple(self, convert_and_read) -> None:
        formats = ("json", "toml")
        for from_ in formats:
            for to in formats:
                output = convert_and_read(
                    "order." + from_,
                    from_,
                    to,
                    indent=Defaults.JSON_INDENT,
                )
                reference = read_file("order." + to)

                message = "failed for {} to {} ({!r} instead of {!r})".format(
                    from_,
                    to,
                    output,
                    reference,
                )
                assert output == reference, message

    def test_sort_keys_simple(self, convert_and_read) -> None:
        formats = ("json", "toml")
        for from_ in formats:
            for to in formats:
                output = convert_and_read(
                    "sorted." + from_,
                    from_,
                    to,
                    indent=Defaults.JSON_INDENT,
                    sort_keys=True,
                )
                reference = read_file("sorted." + to)

                message = "failed for {} to {} ({!r} instead of {!r})".format(
                    from_,
                    to,
                    output,
                    reference,
                )
                assert output == reference, message

    def test_sort_keys_python_without_indent(self, convert_and_read) -> None:
        output = convert_and_read(
            "order.json",
            "json",
            "python",
            indent=None,
            sort_keys=True,
        )
        assert output == b"{'bar': 2, 'baz': 3, 'foo': 1}\n"

    @pytest.mark.parametrize("source", ['7: a\n"7": b\n', "nested: {1.5: x}\n"])
    def test_yaml2json_numeric_key(self, tmp_path, convert_and_read, source) -> None:
        path = tmp_path / "numeric.yaml"
        path.write_text(source, encoding="utf-8")
        with pytest.raises(ValueError, match="numeric key"):
            convert_and_read(str(path), "yaml", "json")

    def test_yaml2json_numeric_key_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "numeric-key-null-value.yaml", "yaml", "json", stringify=True
        )
        expected = b'{"0":null}\n'
        assert output == expected

    def test_yaml2json_bool_null_key(self, convert_and_read) -> None:
        output = convert_and_read(
            "bool-null-key.yaml",
            "yaml",
            "json",
            indent=0,
            stringify=True,
        )
        reference = read_file("bool-null-key.json")
        assert output == reference

    def test_yaml2python_bool_null_key(self, convert_and_read) -> None:
        output = convert_and_read(
            "bool-null-key.yaml",
            "yaml",
            "python",
            indent=None,
        )
        reference = read_file("bool-null-key.py")
        assert output == reference

    def test_yaml2toml_bool_null_key(self, convert_and_read) -> None:
        output = convert_and_read(
            "bool-null-key.yaml",
            "yaml",
            "toml",
            stringify=True,
        )
        reference = read_file("bool-null-key.toml")
        assert output == reference

    def test_yaml2yaml_bool_null_key(self, convert_and_read) -> None:
        output = convert_and_read(
            "bool-null-key.yaml",
            "yaml",
            "yaml",
        )
        reference = read_file("bool-null-key.yaml")

        assert output == reference.lower()

    def test_yaml2toml_timestamp_key(self, convert_and_read) -> None:
        output = convert_and_read(
            "timestamp-key.yaml",
            "yaml",
            "toml",
            stringify=True,
        )
        reference = read_file("timestamp-key.toml")
        assert output == reference

    def test_yaml_colon(self, convert_and_read) -> None:
        output = convert_and_read(
            "colon.yaml",
            "yaml",
            "json",
        )
        reference = read_file("colon.json")
        assert output == reference

    def test_yaml_width_default(self, convert_and_read) -> None:
        output = convert_and_read(
            "long-line.json",
            "json",
            "yaml",
        ).decode("utf-8")
        assert len([char for char in output if char == "\n"]) == 4

    def test_yaml_width_5(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", width=5).decode()
        assert len([char for char in output if char == "\n"]) == 24

    def test_yaml_width_120(self, convert_and_read) -> None:
        output = convert_and_read("long-line.json", "json", "yaml", width=120).decode(
            "utf-8"
        )
        assert len([char for char in output if char == "\n"]) == 4

    def test_yaml_ident_5(self, convert_and_read) -> None:
        output = convert_and_read(
            "long-line.json",
            "json",
            "yaml",
            indent=5,
        ).decode("utf-8")
        assert set(re.findall(r"\n +", output)) == {"\n     ", "\n          "}

    def test_yaml2toml_empty_mapping(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("empty-mapping.yaml", "yaml", "toml")

    def test_yaml2toml_empty_mapping_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "empty-mapping.yaml",
            "yaml",
            "toml",
            stringify=True,
        )
        reference = read_file("empty-mapping.toml")
        assert output == reference

    def test_yaml2toml_numeric_key_null_value(self, convert_and_read) -> None:
        with pytest.raises(ValueError) as exc_info:
            convert_and_read(
                "numeric-key-null-value.yaml",
                "yaml",
                "toml",
            )
        exc_info.match("null value")

    def test_yaml2toml_numeric_key_null_value_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "numeric-key-null-value.yaml",
            "yaml",
            "toml",
            stringify=True,
        )
        reference = read_file("numeric-key-null-value.toml")
        assert output == reference

    def test_yaml_billion_laughs(self, convert_and_read) -> None:
        with pytest.raises(remarshal.TooManyValuesError):
            convert_and_read("lol.yml", "yaml", "json")

    @pytest.mark.parametrize(
        ("document", "maximum"),
        [
            ([], 0),
            ([1, 2, 3], 3),
            ([[], [], []], 3),
            ([[[1]]], 3),
            ({"a": {}, "b": {}}, 2),
            ({"a": {"b": {"c": 1}}}, 3),
        ],
    )
    def test_max_values_counts_nested_values(self, document, maximum) -> None:
        validate_value_count(document, maximum=maximum)

    @pytest.mark.parametrize(
        ("document", "maximum"),
        [
            ([1, 2, 3], 2),
            ([[], [], []], 2),
            ([[[1]]], 2),
            ({"a": {}, "b": {}}, 1),
            ({"a": {"b": {"c": 1}}}, 2),
        ],
    )
    def test_max_values_rejects_nested_values_over_limit(
        self, document, maximum
    ) -> None:
        with pytest.raises(remarshal.TooManyValuesError):
            validate_value_count(document, maximum=maximum)

    def test_max_values_nested_list_end_to_end(self, tmp_path) -> None:
        source = tmp_path / "nested.json"
        source.write_text("[[],[],[]]")
        target = tmp_path / "nested.out.json"

        with pytest.raises(remarshal.TooManyValuesError):
            remarshal.remarshal(
                "json",
                "json",
                str(source),
                str(target),
                max_values=1,
            )

        remarshal.remarshal(
            "json",
            "json",
            str(source),
            str(target),
            max_values=3,
        )
        assert target.read_text() == "[[],[],[]]\n"

    def test_yaml_norway_problem_from_default(self, convert_and_read) -> None:
        output = convert_and_read(
            "norway.yaml",
            "yaml",
            "json",
            indent=None,
        )
        reference = read_file("norway.json")
        assert output == reference

    def test_yaml_norway_problem_from_yaml_1_1(self, convert_and_read) -> None:
        output = convert_and_read(
            "norway.yaml",
            "yaml-1.1",
            "json",
            indent=None,
        )
        reference = read_file("norway-yaml-1.1.json")
        assert output == reference

    def test_yaml_norway_problem_from_yaml_1_2(self, convert_and_read) -> None:
        output = convert_and_read(
            "norway.yaml",
            "yaml-1.2",
            "json",
            indent=None,
        )
        reference = read_file("norway.json")
        assert output == reference

    def test_yaml_norway_problem_to_yaml_1_1(self, convert_and_read) -> None:
        output = convert_and_read(
            "norway.json",
            "json",
            "yaml-1.1",
        )
        reference = read_file("norway-yaml-1.1.yaml")
        assert output == reference

    def test_yaml_norway_problem_to_yaml_1_2(self, convert_and_read) -> None:
        output = convert_and_read(
            "norway.json",
            "json",
            "yaml-1.2",
        )
        reference = read_file("norway-yaml-1.2.yaml")
        assert output == reference

    def test_toml2cbor_date(self, convert_and_read) -> None:
        output = convert_and_read("date.toml", "toml", "cbor")
        reference = read_file("date.cbor")
        assert output == reference

    def test_toml2json_date(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("date.toml", "toml", "json")

    def test_toml2json_date_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "date.toml",
            "toml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("date.json")
        assert output == reference

    def test_toml2msgpack_date(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("date.toml", "toml", "msgpack")

    def test_toml2toml_date(self, convert_and_read) -> None:
        output = convert_and_read("date.toml", "toml", "toml")
        reference = read_file("date.toml")
        assert output == reference

    def test_toml2yaml_date(self, convert_and_read) -> None:
        output = convert_and_read("date.toml", "toml", "yaml")
        reference = read_file("date.yaml")
        assert output == reference

    def test_toml2cbor_datetime_local(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("datetime-local.toml", "toml", "cbor")

    def test_toml2json_datetime_local(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("datetime-local.toml", "toml", "json")

    def test_toml2json_datetime_local_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "datetime-local.toml",
            "toml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("datetime-local.json")
        assert output == reference

    def test_toml2msgpack_datetime_local(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("datetime-local.toml", "toml", "msgpack")

    def test_toml2toml_datetime_local(self, convert_and_read) -> None:
        output = convert_and_read("datetime-local.toml", "toml", "toml")
        reference = read_file("datetime-local.toml")
        assert output == reference

    def test_toml2yaml_datetime_local(self, convert_and_read) -> None:
        output = convert_and_read("datetime-local.toml", "toml", "yaml")
        reference = read_file("datetime-local.yaml")
        assert output == reference

    def test_toml2cbor_datetime_tz(self, convert_and_read) -> None:
        output = convert_and_read("datetime-tz.toml", "toml", "cbor")
        reference = read_file("datetime-tz.cbor")
        assert output == reference

    def test_toml2json_datetime_tz(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("datetime-tz.toml", "toml", "json")

    def test_toml2json_datetime_tz_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "datetime-tz.toml",
            "toml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("datetime-tz.json")
        assert output == reference

    def test_toml2msgpack_datetime_tz(self, convert_and_read) -> None:
        output = convert_and_read("datetime-tz.toml", "toml", "msgpack")
        reference = read_file("datetime-tz.msgpack")
        assert output == reference

    def test_toml2toml_datetime_tz(self, convert_and_read) -> None:
        output = convert_and_read("datetime-tz.toml", "toml", "toml")
        reference = read_file("datetime-tz.toml")
        assert output == reference

    def test_toml2yaml_datetime_tz(self, convert_and_read) -> None:
        output = convert_and_read("datetime-tz.toml", "toml", "yaml")
        reference = read_file("datetime-tz.yaml")
        assert output == reference

    def test_toml2cbor_time(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("time.toml", "toml", "cbor")

    def test_toml2json_time(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("time.toml", "toml", "json")

    def test_toml2json_time_stringify(self, convert_and_read) -> None:
        output = convert_and_read(
            "time.toml",
            "toml",
            "json",
            indent=Defaults.JSON_INDENT,
            stringify=True,
        )
        reference = read_file("time.json")
        assert output == reference

    def test_toml2msgpack_time(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("time.toml", "toml", "msgpack")

    def test_toml2toml_time_stringify(self, convert_and_read) -> None:
        output = convert_and_read("time.toml", "toml", "toml")
        reference = read_file("time.toml")
        assert output == reference

    def test_toml2yaml_time(self, convert_and_read) -> None:
        with pytest.raises(ValueError):
            convert_and_read("time.toml", "toml", "yaml")

    # TOML 1.1 tests.
    def test_toml_1_1_inline_table(self, convert_and_read) -> None:
        output = convert_and_read("toml-1.1-inline-table.toml", "toml", "json")
        reference = read_file("toml-1.1-inline-table.json")
        assert output == reference

    def test_toml_1_1_hex_escape(self, convert_and_read) -> None:
        output = convert_and_read("toml-1.1-hex-escape.toml", "toml", "json")
        reference = read_file("toml-1.1-hex-escape.json")
        assert output == reference

    def test_toml_1_1_e_escape(self, convert_and_read) -> None:
        output = convert_and_read("toml-1.1-e-escape.toml", "toml", "json")
        reference = read_file("toml-1.1-e-escape.json")
        assert output == reference

    def test_toml_1_1_optional_seconds(self, convert_and_read) -> None:
        output = convert_and_read(
            "toml-1.1-optional-seconds.toml", "toml", "json", stringify=True
        )
        reference = read_file("toml-1.1-optional-seconds.json")
        assert output == reference


def _translate(
    tmp_path: Path,
    input_data: bytes,
    input_format: str,
    output_format: str,
    *,
    yaml_tags: bool = True,
) -> bytes:
    input_path = tmp_path / "input"
    output_path = tmp_path / "output"
    input_path.write_bytes(input_data)

    remarshal.remarshal(
        input_format,
        output_format,
        str(input_path),
        str(output_path),
        yaml_tags=yaml_tags,
    )

    return output_path.read_bytes()


class TestTranslateTags:
    def test_envelope_to_yaml_mapping(self, tmp_path) -> None:
        output = _translate(
            tmp_path,
            b'{"!my-tag": {"foo": "bar", "baz": 123}}',
            "json",
            "yaml",
        )
        reference = b"!my-tag\nfoo: bar\nbaz: 123\n"
        assert output == reference

    def test_envelope_to_yaml_scalar(self, tmp_path) -> None:
        output = _translate(
            tmp_path,
            b'{"password": {"!secret": "db_password"}}',
            "json",
            "yaml",
        )
        reference = b"password: !secret db_password\n"
        assert output == reference

    def test_yaml_tag_to_json_envelope(self, tmp_path) -> None:
        output = _translate(
            tmp_path,
            b"a: !secret my_name\nb: !my-tag\n  foo: bar\n",
            "yaml",
            "json",
        )
        reference = b'{"a":{"!secret":"my_name"},"b":{"!my-tag":{"foo":"bar"}}}\n'
        assert output == reference

    def test_tag_on_sequence_item(self, tmp_path) -> None:
        output = _translate(
            tmp_path,
            b"- !tag1 x\n- plain\n",
            "yaml",
            "json",
        )
        reference = b'[{"!tag1":"x"},"plain"]\n'
        assert output == reference

    def test_round_trip_yaml_json_yaml(self, tmp_path) -> None:
        source = b"name: !secret pw\nlist:\n- !tag1 a\n- b\nmap: !m\n  k: v\n"
        as_json = _translate(tmp_path, source, "yaml", "json")
        as_yaml = _translate(tmp_path, as_json, "json", "yaml")
        assert as_yaml == source

    def test_without_flag_no_translation(self, tmp_path) -> None:
        # The envelope key is emitted literally, not as a tag.
        output = _translate(
            tmp_path,
            b'{"!my-tag": {"foo": "bar"}}',
            "json",
            "yaml",
            yaml_tags=False,
        )
        reference = b"'!my-tag':\n  foo: bar\n"
        assert output == reference

    def test_yaml_tags_preserved_without_flag(self, tmp_path) -> None:
        # YAML-to-YAML keeps tags even without the option.
        output = _translate(
            tmp_path,
            b"a: !secret my_name\n",
            "yaml",
            "yaml",
            yaml_tags=False,
        )
        reference = b"a: !secret my_name\n"
        assert output == reference

    def test_tag_to_tagless_without_flag_errors(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="--yaml-tags"):
            _translate(
                tmp_path,
                b"a: !secret my_name\n",
                "yaml",
                "json",
                yaml_tags=False,
            )

    def test_standard_tags_unaffected(self, tmp_path) -> None:
        output = _translate(
            tmp_path,
            b"a: !!str 7\nb: 7\n",
            "yaml",
            "json",
        )
        reference = b'{"a":"7","b":7}\n'
        assert output == reference


class TestTagConversion:
    def test_tags_to_envelopes(self) -> None:
        doc = {"a": TaggedValue("!secret", "x"), "b": [TaggedValue("!t", 1)]}
        assert tags_to_envelopes(doc) == {"a": {"!secret": "x"}, "b": [{"!t": 1}]}

    def test_envelopes_to_tags(self) -> None:
        doc = {"a": {"!secret": "x"}, "b": [{"!t": 1}]}
        assert envelopes_to_tags(doc) == {
            "a": TaggedValue("!secret", "x"),
            "b": [TaggedValue("!t", 1)],
        }

    def test_envelopes_to_tags_ignores_multi_key(self) -> None:
        doc = {"!my-tag": 1, "other": 2}
        assert envelopes_to_tags(doc) == doc

    def test_envelopes_to_tags_ignores_non_bang_key(self) -> None:
        doc = {"plain": 1}
        assert envelopes_to_tags(doc) == doc

    def test_round_trip_is_identity(self) -> None:
        doc = {"a": TaggedValue("!secret", {"b": TaggedValue("!inner", [1, 2])})}
        assert envelopes_to_tags(tags_to_envelopes(doc)) == doc


class TestRejectSpecialKeys:
    def test_datetime_key_raises_datetime_error(self) -> None:
        # datetime.datetime is a subclass of datetime.date; the more specific
        # check must come first so the error message is accurate.
        dt = datetime.datetime(2024, 1, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        with pytest.raises(TypeError, match="date-time key"):
            reject_special_keys(dt)

    def test_date_key_raises_date_error(self) -> None:
        with pytest.raises(TypeError, match="date key"):
            reject_special_keys(datetime.date(2024, 1, 1))

    def test_time_key_raises_time_error(self) -> None:
        with pytest.raises(TypeError, match="time key"):
            reject_special_keys(datetime.time(12, 0, 0))

    def test_bool_key_raises_boolean_error(self) -> None:
        key = True
        with pytest.raises(TypeError, match="boolean key"):
            reject_special_keys(key)

    def test_none_key_raises_null_error(self) -> None:
        with pytest.raises(TypeError, match="null key"):
            reject_special_keys(None)

    def test_string_key_passes_through(self) -> None:
        assert reject_special_keys("hello") == "hello"


if __name__ == "__main__":
    pytest.main()
