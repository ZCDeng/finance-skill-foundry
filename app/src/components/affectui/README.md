# AffectUI Clean

Adapted from [flohoeller/affectui at c4ca5e1f70da04c2f360736ca4cae92480dca983](https://github.com/flohoeller/affectui/tree/c4ca5e1f70da04c2f360736ca4cae92480dca983/components) under the [MIT license](LICENSE).

Each TSX file corresponds to the upstream file of the same name. The selected styles and keyframes live in `affectui.css`.

* `tool-call-card-clean.tsx` keeps the compact group, recent icon stack and status transitions. BoardUI handles disclosure. Rows take only a key, a display name and a status.
* `thinking-loader-clean.tsx` keeps the eight-ray spinner and label transition. The conversation supplies the current label.
* `message-actions-clean.tsx` keeps the copy action and temporary feedback. Only the verified answer reaches this control. Feedback reflects the clipboard write result.
