"""Terminal soft wraps for the command line left in the scrollback."""

from prompt_toolkit.formatted_text.utils import fragment_list_len, fragment_list_width
from prompt_toolkit.output.vt100 import Vt100_Output
from prompt_toolkit.utils import get_cwidth


def _soft_rows(window, width):
    """Screen rows that continue the line of the row above.

    Maps the row to whether the row above may be padded with spaces up to the
    last column: with wide characters an unused last column is not a space of
    the line, so padding it would change the copied text.
    """
    info = window.render_info
    rows: dict[int, bool] = {}
    # Uses the private offsets of WindowRenderInfo: there is no public way to
    # get the position of the window on the screen.
    if info is None or info._x_offset or info.window_width != width:
        return rows
    prev = None
    for y, (lineno, _) in sorted(info.visible_line_to_row_col.items()):
        if lineno == prev and 0 < y < info.window_height:
            line = info.ui_content.get_line(lineno)
            rows[y + info._y_offset] = fragment_list_width(line) == fragment_list_len(
                line
            )
        prev = lineno
    return rows


def enable_soft_wrap(app):
    """Make the final render of ``app`` wrap long lines with terminal soft wraps.

    prompt_toolkit wraps long lines itself: it turns the terminal autowrap off
    and writes ``\\r\\n`` between the rows of one line. The terminal records
    those as hard line breaks, so a wrapped command selected in the scrollback
    is copied as several lines. In the final render (the one that stays in the
    scrollback) the rows of one line are written through the terminal autowrap
    instead, so the terminal keeps them joined.
    """
    out = app.output
    if not isinstance(out, Vt100_Output):
        return
    render = app.renderer.render
    raw_write, raw_forward = out.write, out.cursor_forward

    def render_soft(app_, layout, is_done=False):
        if not is_done:
            return render(app_, layout)

        # The final render repaints everything starting from row 0.
        width = out.get_size().columns
        row = col = 0
        pending = False  # the cursor waits past the last column to wrap
        soft = None

        def write(data):
            nonlocal row, col, pending, soft
            if "\n" not in data:
                col = 0 if data == "\r" else col + get_cwidth(data)
                pending = False
                return raw_write(data)
            if soft is None:  # the layout is known only once drawing started
                soft = _soft_rows(layout.current_window, width)
            for _ in range(data.count("\n")):
                row += 1
                if pending:
                    # Nothing was drawn on the wrapped row: wrap with a space.
                    raw_write(" ")
                    col = 1
                gap = width - col
                pending = row in soft and (not gap or soft[row])
                # Attributes are reset before a row change: the pad is plain.
                raw_write(" " * gap if pending else "\r\n")
                col = 0

        def cursor_forward(amount):
            nonlocal col, pending
            if pending and amount:
                # A cursor move would cancel the pending wrap.
                raw_write(" " * amount)
                pending = False
            else:
                raw_forward(amount)
            col += amount

        patch = {
            "write": write,
            "cursor_forward": cursor_forward,
            "disable_autowrap": lambda: None,
        }
        for name, func in patch.items():
            setattr(out, name, func)
        try:
            render(app_, layout, is_done=True)
        finally:
            for name in patch:
                delattr(out, name)

    app.renderer.render = render_soft
