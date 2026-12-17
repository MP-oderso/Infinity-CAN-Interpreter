from data_processing.lay_parquet import ParquetConverter
from data_processing.message_matrix import ParquetReader, TestDay

# Shared setting for conversion and reading:
#   True  -> downsampling (samplerate in ParquetConverter, default 50 ms), Parquet to/from sorted_data
#   False -> all raw data, Parquet to/from data
DOWNSAMPLING = True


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
    # download the .mat files from the OneDrive and save them as Parquet (data or sorted_data)
    ParquetConverter(downsampling=DOWNSAMPLING).convert_all()


def read_data() -> dict[str, TestDay]:
    # read the test days from the same folder; devices are loaded on first access (day["AMS"])
    return ParquetReader(downsampling=DOWNSAMPLING).read_all_test_days()


if __name__ == "__main__":
    convert_data()
    test_days = read_data()
    for day in test_days.values():
        print(f"{day.date}: {len(day.files)} files | devices with data: {', '.join(day.devices_with_data)}")
