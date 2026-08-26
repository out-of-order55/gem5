"""Drop the x87 stack aliases from pre-RegClass x86 checkpoints."""

depends = "register-files"


def upgrader(cpt):
    if cpt.get("root", "isa", fallback="") != "x86":
        return

    # Before the RegClass checkpoint conversion, x86 serialized 56 floating
    # point registers: 48 physical registers plus eight x87 stack aliases.
    # The aliases are views of the first eight registers, so preserve only the
    # physical state expected by current gem5 (48 * 8 bytes).
    for section in cpt.sections():
        values = cpt.get(section, "regs.floating_point", fallback="").split()
        if len(values) == 56 * 8:
            cpt.set(section, "regs.floating_point", " ".join(values[: 48 * 8]))

        # Matrix registers were added after these checkpoints were created.
        # X86 has no architectural matrix register state in this configuration,
        # but the generic register serializer still requires the empty field.
        if cpt.has_option(section, "regs.integer"):
            if not cpt.has_option(section, "regs.matrix"):
                cpt.set(section, "regs.matrix", "")

        # The old SymbolTable format had no type field. Current gem5 reads it
        # as optional, but adding its known default avoids a warning per symbol
        # when restoring full-system checkpoints with large kernel symtabs.
        for option, value in list(cpt[section].items()):
            if option.endswith(".size") and option.startswith("symtab"):
                base = option[:-5]
                for index in range(int(value)):
                    type_name = f"{base}.type_{index}"
                    if not cpt.has_option(section, type_name):
                        cpt.set(section, type_name, "0")
