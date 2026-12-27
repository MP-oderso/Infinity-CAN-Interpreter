from data_processing.lay_parquet import ParquetConverter
from data_processing.message_matrix import ParquetReader, TestDay


class Application:
    def __init__(self, name, version, description, developers, maintainer, tags):
        self.name = name
        self.version = version
        self.description = description
        self.developers = developers
        self.maintainer = maintainer
        self.tags = tags

    def status(self):
        return (f"{self.name} {self.version}: {self.description} \n"
                f"Team: {', '.join(self.developers)} \n"
                f"Maintainer: {self.maintainer} \n"
                f"Tags: {', '.join(self.tags)} \n")


def convert_data():
    # download the .mat files from the OneDrive that are not converted yet and save them as
    # Parquet in sorted_data (always downsampled to 50 ms)
    ParquetConverter().convert_all()


def read_data() -> dict[str, TestDay]:
    # read the test days from sorted_data; devices are loaded on first access (day["AMS"])
    return ParquetReader().read_all_test_days()


if __name__ == "__main__":
    convert_data()
    test_days = read_data()
    for day in test_days.values():
        print(f"{day.date}: {len(day.files)} files | devices with data: {', '.join(day.devices_with_data)}")
