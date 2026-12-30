// Read-only JXA. Opening an app and requesting Automation are macOS operations.
function run(args) {
    const kind = args[0], app = Application('/System/Applications/' + kind + '.app');
    const data = [], day = 86400000;
    const until = new Date(Date.now() + 366 * day), since = new Date(Date.now() - 730 * day);
    if (kind === 'Notes') {
        for (const note of app.notes()) {
            if (note.passwordProtected() || note.shared()) continue;
            const folder = note.container().name();
            if (/^(Recently Deleted|Недавно удаленные|Недавно удалённые)$/i.test(folder)) continue;
            data.push({id:note.id(), title:note.name(), body:note.plaintext(), group:folder,
                       started:note.creationDate(), updated:note.modificationDate()});
        }
    } else if (kind === 'Reminders') {
        for (const list of app.lists()) {
            const group = list.name();
            for (const r of list.reminders()) {
                data.push({id:r.id(), title:r.name(), group:group, body:r.body(), done:r.completed(),
                           completed:r.completionDate(), due:r.dueDate(), alert:r.remindMeDate(),
                           started:r.creationDate(), updated:r.modificationDate()});
            }
        }
    } else if (kind === 'Calendar') {
        for (const cal of app.calendars()) {
            const group = cal.name();
            for (const e of cal.events.whose({startDate:{_lessThan:until}})()) {
                const end = e.endDate(), repeat = e.recurrence();
                if (end < since && !repeat) continue;
                data.push({id:e.uid(), title:e.summary(), body:e.description(), group:group,
                           started:e.startDate(), end:end, updated:e.stampDate(), status:e.status(),
                           allDay:e.alldayEvent(), recurrence:repeat, excluded:e.excludedDates()});
            }
        }
    } else throw Error('Unknown application');
    return JSON.stringify(data);
}
