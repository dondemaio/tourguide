// Shared locale-independent clock entry with keyboard input and graphical suggestions.
function attachClockPicker(control, allowMidnight = false) {
    control.placeholder = "HH:mm";
    control.title = "24-hour time (HH:mm)";
    const id = allowMidnight ? "clock-closing-times" : "clock-times";
    if (!document.getElementById(id)) {
        const list = document.createElement("datalist");
        list.id = id;
        for (let hour=0; hour<24; hour++) {
            for (let minute=0; minute<60; minute+=15) {
                const value = String(hour).padStart(2,"0")+":"+String(minute).padStart(2,"0");
                list.append(new Option(value,value));
            }
        }
        if (allowMidnight) list.append(new Option("24:00","24:00"));
        document.body.append(list);
    }
    control.setAttribute("list",id);
    control.inputMode = "text";
    return control;
}
