import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Icons.js" as Icons

// Progress: a scorecard of how much of the library is tagged, by year, source and album.
// Every row opens exactly the photos it counts.
Rectangle {
    id: page
    color: Theme.bg
    signal openFiltered(var tags, int year, bool untagged)
    signal openAlbum(string name)
    signal navigate(string section)

    property var card: ({ total: 0, tagged: 0, untagged: 0, people: 0, events: 0, places: 0,
                          photos: 0, videos: 0, years: [], sources: [], albums: [] })
    property string albumQuery: ""
    function refresh() { if (visible) card = library.scorecard() }
    function n(v) { return Number(v || 0).toLocaleString(Qt.locale("en_US"), "f", 0) }
    function items(v) { return n(v) + (v === 1 ? " item" : " items") }
    function pct(a, b) { return b > 0 ? Math.round(100 * a / b) : 0 }
    onVisibleChanged: refresh()
    Connections {
        target: library
        function onTagsChanged() { page.refresh() }
        function onChanged() { page.refresh() }
    }

    // ---- a table section: header + rows
    component Section: ColumnLayout {
        property string title
        property string hint
        Layout.fillWidth: true
        Layout.leftMargin: 32; Layout.rightMargin: 32
        spacing: 2
        Label { text: parent.title; font.pixelSize: 18; font.weight: Font.DemiBold; Layout.topMargin: 6 }
        Label { visible: text !== ""; text: parent.hint; color: Theme.textDim; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.bottomMargin: 6 }
    }
    component Row_: AbstractButton {
        id: r
        property string name
        property string detail
        property int total
        property int done
        property string linkText  // the link on the right
        // (an inline component can't see the page's id: its own number format)
        function fmt(v) { return Number(v || 0).toLocaleString(Qt.locale("en_US"), "f", 0) }
        Layout.fillWidth: true
        implicitHeight: 40
        hoverEnabled: true
        Accessible.name: name + ", " + done + " of " + total + " tagged"
        background: Rectangle { radius: 6; color: r.hovered ? Theme.hover : "transparent"; border.width: r.visualFocus ? 2 : 0; border.color: Theme.accent }
        contentItem: RowLayout {
            spacing: 12
            Label { Layout.leftMargin: 10; Layout.preferredWidth: 220; text: r.name; font.pixelSize: 14; elide: Text.ElideRight }
            Label { Layout.preferredWidth: 110; text: r.detail; color: Theme.textDim; font.pixelSize: 12; elide: Text.ElideRight }
            Bar { Layout.fillWidth: true; Layout.minimumWidth: 80; value: r.total ? r.done / r.total : 0 }
            Label { Layout.preferredWidth: 150; horizontalAlignment: Text.AlignRight; text: r.fmt(r.done) + " of " + r.fmt(r.total); color: Theme.textMuted; font.pixelSize: 12 }
            Label { Layout.preferredWidth: 150; Layout.rightMargin: 10; horizontalAlignment: Text.AlignRight; text: r.linkText
                    color: r.total - r.done > 0 ? Theme.accent : Theme.good; font.pixelSize: 12 }
        }
    }

    // a thin bar: the tagged share
    component Bar: Rectangle {
        property real value: 0  // 0..1
        implicitHeight: 6
        radius: 3
        color: "#333333"
        Rectangle { width: parent.width * Math.max(0, Math.min(1, parent.value)); height: parent.height; radius: 3; color: parent.value >= 1 ? Theme.good : Theme.accent }
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 18

            ColumnLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 32; Layout.rightMargin: 32; Layout.topMargin: 24
                spacing: 4
                Label { text: "Progress"; font.pixelSize: 28; font.weight: Font.DemiBold }
                Label {
                    text: "How much of " + library.libraryName + " is tagged. A photo counts as tagged when it has a "
                          + "person, place, event or other tag of its own; WhatsApp, Camera and the like are added automatically and don't count."
                    color: Theme.textDim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
                }
            }

            // ---- the scorecard
            Flow {
                Layout.fillWidth: true
                Layout.leftMargin: 32; Layout.rightMargin: 32
                spacing: 12
                Repeater {
                    model: [
                        { key: "tagged", big: page.pct(page.card.tagged, page.card.total) + "%", label: "tagged",
                          sub: page.n(page.card.tagged) + " of " + page.items(page.card.total), bar: true },
                        { key: "untagged", big: page.n(page.card.untagged), label: "untagged",
                          sub: page.card.untagged > 0 ? "Show them ›" : "Nothing left", bar: false },
                        { key: "people", big: page.n(page.card.people), label: "with a person", sub: "People ›", bar: false },
                        { key: "events", big: page.n(page.card.events), label: "with an event", sub: "Albums ›", bar: false },
                        { key: "places", big: page.n(page.card.places), label: "with a place", sub: "Places ›", bar: false }
                    ]
                    delegate: AbstractButton {
                        id: stat
                        required property var modelData
                        objectName: "stat_" + modelData.key
                        width: 200; height: 112
                        hoverEnabled: true
                        Accessible.name: modelData.big + " " + modelData.label
                        onClicked: {
                            if (modelData.key === "untagged") page.openFiltered([], 0, true)
                            else if (modelData.key === "people") page.navigate("people")
                            else if (modelData.key === "places") page.navigate("places")
                            else if (modelData.key === "events") page.navigate("albums")
                        }
                        background: Rectangle {
                            radius: 8
                            color: stat.hovered && stat.modelData.key !== "tagged" ? Theme.hover : Theme.card
                            border.color: stat.visualFocus ? Theme.accent : Theme.border
                        }
                        contentItem: ColumnLayout {
                            spacing: 2
                            Item { Layout.fillHeight: true }
                            Label { Layout.leftMargin: 16; text: stat.modelData.big; font.pixelSize: 30; font.weight: Font.DemiBold
                                    color: stat.modelData.key === "untagged" && page.card.untagged > 0 ? Theme.warn : Theme.text }
                            Label { Layout.leftMargin: 16; text: stat.modelData.label; color: Theme.textDim; font.pixelSize: 13 }
                            Bar { visible: stat.modelData.bar; Layout.fillWidth: true; Layout.leftMargin: 16; Layout.rightMargin: 16; Layout.topMargin: 4
                                  value: page.card.total ? page.card.tagged / page.card.total : 0 }
                            Label { Layout.leftMargin: 16; text: stat.modelData.sub; color: Theme.textDim; font.pixelSize: 11 }
                            Item { Layout.fillHeight: true }
                        }
                    }
                }
            }

            Section { title: "By year"; hint: "Work year by year: each row opens that year's untagged photos." }
            ColumnLayout {
                Layout.fillWidth: true; Layout.leftMargin: 32; Layout.rightMargin: 32; spacing: 0
                Repeater {
                    model: page.card.years
                    delegate: Row_ {
                        required property var modelData
                        objectName: "year_" + modelData.year
                        name: modelData.year ? String(modelData.year) : "Undated"
                        detail: page.items(modelData.total)
                        total: modelData.total
                        done: modelData.tagged
                        linkText: modelData.untagged > 0 ? page.n(modelData.untagged) + " untagged ›" : "All tagged ✓"
                        enabled: modelData.year > 0 || modelData.untagged > 0
                        onClicked: page.openFiltered([], modelData.year, modelData.untagged > 0)
                    }
                }
            }

            Section { visible: page.card.sources.length > 0; title: "By source"; hint: "Where photos came from. WhatsApp is usually the biggest untagged pile." }
            ColumnLayout {
                Layout.fillWidth: true; Layout.leftMargin: 32; Layout.rightMargin: 32; spacing: 0
                Repeater {
                    model: page.card.sources
                    delegate: Row_ {
                        required property var modelData
                        name: modelData.source
                        detail: page.items(modelData.total)
                        total: modelData.total
                        done: modelData.tagged
                        linkText: modelData.untagged > 0 ? page.n(modelData.untagged) + " untagged ›" : "All tagged ✓"
                        onClicked: page.openFiltered([modelData.source], 0, modelData.untagged > 0)
                    }
                }
            }

            Section {
                title: "By album"
                hint: "Per album: how many of its photos also have another tag of their own. Photos with only this album's tag (often a folder name) may need a person, place or event."
            }
            TextField {
                Layout.leftMargin: 32
                Layout.preferredWidth: 280
                placeholderText: "Find an album"
                onTextEdited: page.albumQuery = text
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.leftMargin: 32; Layout.rightMargin: 32; Layout.bottomMargin: 32; spacing: 0
                Repeater {
                    model: page.card.albums.filter(a => a.name.toLowerCase().indexOf(page.albumQuery.toLowerCase()) >= 0)
                    delegate: Row_ {
                        required property var modelData
                        name: modelData.name
                        detail: modelData.kindLabel + " · " + page.n(modelData.total)
                        total: modelData.total
                        done: modelData.more
                        linkText: modelData.only > 0 ? page.n(modelData.only) + " only this ›" : "Open ›"
                        onClicked: page.openAlbum(modelData.name)
                    }
                }
            }
        }
    }
}
