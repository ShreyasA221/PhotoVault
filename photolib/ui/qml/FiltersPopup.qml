import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Year, date range, print status and "untagged only" filters for the timeline search.
Popup {
    id: popup
    width: 320
    padding: 16
    focus: true
    onOpened: {
        fromField.text = library.dateFrom
        toField.text = library.dateTo
        dateError.visible = false
    }
    background: Rectangle { radius: 8; color: "#2c2c2c"; border.color: "#3d3d3d" }

    contentItem: ColumnLayout {
        spacing: 12

        Label { text: "Year"; font.pixelSize: 13; font.weight: Font.DemiBold }
        ComboBox {
            id: yearBox
            Layout.fillWidth: true
            model: ["Any year"].concat(library.allYears.map(y => String(y)))
            currentIndex: library.filterYear ? Math.max(0, model.indexOf(String(library.filterYear))) : 0
            onActivated: (index) => library.filterYear = index === 0 ? 0 : parseInt(model[index])
        }

        Label { text: "Date range"; font.pixelSize: 13; font.weight: Font.DemiBold }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            TextField {
                id: fromField
                Layout.fillWidth: true
                placeholderText: "From YYYY-MM-DD"
                inputMask: ""
                Accessible.name: "From date"
                onAccepted: popup.applyDates()
            }
            TextField {
                id: toField
                Layout.fillWidth: true
                placeholderText: "To YYYY-MM-DD"
                Accessible.name: "To date"
                onAccepted: popup.applyDates()
            }
        }
        Label {
            id: dateError
            visible: false
            text: "Use dates like 2019-10-27."
            color: Theme.warn
            font.pixelSize: 12
        }
        FlatButton { variant: "field"; text: "Apply dates"; onClicked: popup.applyDates() }

        Label { text: "Prints"; font.pixelSize: 13; font.weight: Font.DemiBold }
        ComboBox {
            Layout.fillWidth: true
            Accessible.name: "Print status"
            model: library.printFilterOptions
            textRole: "label"
            currentIndex: library.printFilterOptions.findIndex(o => o.key === library.printFilter)
            onActivated: (index) => library.printFilter = library.printFilterOptions[index].key
        }

        CheckBox {
            text: "Untagged only"
            checked: library.untaggedOnly
            onToggled: library.untaggedOnly = checked
        }

        RowLayout {
            Layout.fillWidth: true
            FlatButton { text: "Clear search"; enabled: library.isSearch; onClicked: { library.clearSearch(); popup.close() } }
            Item { Layout.fillWidth: true }
            FlatButton { variant: "accent"; text: "Done"; onClicked: popup.close() }
        }
    }

    function applyDates() {
        dateError.visible = !library.setDateRange(fromField.text, toField.text)
    }
}
