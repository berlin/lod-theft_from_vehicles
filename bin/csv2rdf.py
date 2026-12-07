import argparse
import csv
import hashlib
import json
import logging
import sys
from collections import Counter, defaultdict
from datetime import datetime

from rdflib import DCTERMS, BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import ORG, RDF, RDFS, SKOS, XSD, DefinedNamespace
from slugify import slugify

LOG = logging.getLogger(__name__)
logging.basicConfig(level=logging.DEBUG)

EXPECTED_STRUCTURE = [
    "ANGELEGT_AM",
    "TATZEIT_ANFANG_DATUM",
    "TATZEIT_ANFANG_STUNDE",
    "TATZEIT_ENDE_DATUM",
    "TATZEIT_ENDE_STUNDE",
    "LOR",
    "SCHADENSHOEHE",
    "VERSUCH",
    "DELIKT",
    "EINDRINGEN_IN_KFZ",
    "ERLANGTES_GUT"
]

with open("data/mapping/crime_types.json", encoding="utf-8") as f:
    CRIME_TYPE_MAPPING = json.load(f)


# Namespaces
BERLIN_BASE = Namespace("https://berlin.github.io/")
BO_BASE = Namespace("https://berlinonline.github.io/")
TFV = Namespace(f"{BERLIN_BASE}lod-theft_from_vehicles/")
TFVTHEFT = Namespace(f"{TFV}theft/")
TFVGOODS = Namespace(f"{TFV}goods/")
TFVWOE = Namespace(f"{TFV}woe/")
TFVSET = Namespace(f"{TFV}set/")
BLNAL = Namespace(f"{BERLIN_BASE}lod-vocabulary/blnal/")
LORVOC = Namespace(f"{BERLIN_BASE}lod-vocabulary/lorunits/")
LOR = Namespace(f"{BO_BASE}lod-berlin-lor/")

class CUBE(DefinedNamespace):
    Constraint: URIRef
    Cube: URIRef
    KeyDimension: URIRef
    MeasureDimension: URIRef
    Observation: URIRef
    ObservationSet: URIRef
    Undefined: URIRef
    observation: URIRef
    observationConstraint: URIRef
    observationSet: URIRef
    observedBy: URIRef

    _NS = Namespace("https://cube.link/")

class CRIMEVOC(DefinedNamespace):
    PKSKey: URIRef
    hasAmountOfDamage: URIRef
    hasCrimeType: URIRef
    wasAttempted: URIRef

    _NS = Namespace('https://berlin.github.io/lod-vocabulary/crimevoc/')

class TFVVOC(DefinedNamespace):
    hasStolenGoods: URIRef
    hasWayOfEntry: URIRef
    TheftFromVehicleEvent: URIRef
    TypeOfStolenGoods: URIRef
    WayOfEntry: URIRef

    _NS = Namespace(f"{TFV}vocab/")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Convert diebstahl_aus_kfz.csv to RDF"
    )

    parser.add_argument(
        "input",
        help="Path to the input CSV file"
    )

    return parser.parse_args()

def convert_german_date(german_date: str) -> str:
    """Convenience function to convert a German date string (DD.MM.YYYY) to
    an ISO8601 string (YYYY-MM-DD).

    Args:
        german_date (str): The German date string

    Returns:
        str: The ISO8601 string
    """
    # TODO: this should move to a library of helper functions, can be used elsewhere
    parsed_date = datetime.strptime(german_date.strip(), '%d.%m.%Y').date()
    return parsed_date.isoformat()

def pad_time(time_string) -> str:
    """Accept a partial time string of either "HH", "HH:MM" or "HH:MM:SS".
    Return a complete time string by padding the missing parts with "00".

    Args:
        time_string (_type_): the partial time string

    Returns:
        str: the complete time string
    """
    # TODO: this should move to a library of helper functions, can be used elsewhere
    format = {
        0: "%H",
        1: "%H:%M",
        2: "%H:%M:%S",
    }[time_string.count(":")]
    return str(datetime.strptime(time_string, format).time())

def booleanize(value: str, truthy: str, falsy: str) -> bool:
    # TODO: this should move to a library of helper functions, can be used elsewhere
    if value == truthy:
        return True
    if value == falsy:
        return False
    raise ValueError(f"{value} must be either '{truthy}' or '{falsy}'.")

def create_slug(text: str) -> str:
    """Convenience function to create a slug from a string. Will raise
    a ValueError if `text` is None or empty.

    Args:
        text (str): input text

    Returns:
        str: slug
    """
    if not text:
        raise ValueError("Can only create a slug if input is not empty.")
    return slugify(text)

def parse_stolen_goods(text: str) -> list[str]:
    """Parse a semicolon-separate list of stolen goods. Complication:
    Some elements are comma-separated lists themselves. I'm assuming that's
    an entry error, but its a very prominent one.
    Raise a ValueError if input is empty or "unbekannt".

    Args:
        text (str): the input list string

    Returns:
        list[str]: the output list
    """
    if not text or text == "unbekannt":
        raise ValueError(f" '{text}' cannot be parsed into a list of goods.")

    # annoying corner cases:
    # "Navigationssystem (Einbaugerät, fest)"
    # "Navigationssystem (Handgerät, mobil)"

    # handle annoying corner cases:
    # this is super inefficient, but I don't care
    # it's a data entry problem that should be fixed at the source, then I can remove this code here and
    # just split once by ;
    text = text.replace(", fest", "| fest")
    text = text.replace(", mobil", "| mobil")

    # split by ;
    elements = [element.strip() for element in text.split(';')]

    # nested list:
    elements = [[item.strip() for item in element.split(',')] for element in elements]
    # flattened list:
    flattened = [*sublist for sublist in elements]

    # handle annoying corner cases:
    flattened = [element.replace("| fest", ", fest") for element in flattened]
    flattened = [element.replace("| mobil", ", mobil") for element in flattened]

    return flattened

def main():
    args = parse_args()

    graph = Graph()

    with open(args.input, newline="", encoding="utf-8-sig") as infile:
        reader = csv.DictReader(infile)

        if reader.fieldnames is None:
            sys.exit("Error: input file has no header.")

        if EXPECTED_STRUCTURE != reader.fieldnames:
            LOG.warning(f" header of {args.input} is not equal to {EXPECTED_STRUCTURE}!")

        # Calculate the hash for each row.
        hashes = []
        # hash on everything
        hash_columns = EXPECTED_STRUCTURE
        rows = list(reader)
        
        for row in rows:
            # Separator prevents ambiguities such as
            # ("ab", "c") and ("a", "bc").
            value = "\x1f".join(row[column] for column in hash_columns)

            hash_value = hashlib.blake2b(
                value.encode("utf-8"),
                digest_size=8
            ).hexdigest()

            hashes.append(hash_value)

        # Determine which hashes occur more than once.
        hash_counts = Counter(hashes)
        # Keep track of the current occurrence of duplicate hashes.
        duplicate_counters = defaultdict(int)

        for index, (row, hash_value) in enumerate(zip(rows, hashes)):
            if hash_counts[hash_value] > 1:
                counter = duplicate_counters[hash_value]
                duplicate_counters[hash_value] += 1

                row_id = f"{hash_value}-{counter:02d}"
            else:
                row_id = hash_value

            theft_res = TFVTHEFT[row_id]
            graph.add( (theft_res, RDF.type, CUBE.Observation) )
            graph.add( (theft_res, RDF.type, TFVVOC.TheftFromVehicleEvent) )
            LOG.info(f" {index}: {theft_res}")

            creation_date = convert_german_date(row['ANGELEGT_AM'])
            graph.add( (theft_res, DCTERMS.created, Literal(creation_date, datatype=XSD.date)) )

            start_date = convert_german_date(row['TATZEIT_ANFANG_DATUM'])
            graph.add( (theft_res, BLNAL.hasStartDate, Literal(start_date, datatype=XSD.date)) )
            year = start_date.split('-')[0]
            graph.add( (TFVSET[f'os_{year}'], CUBE.observation, theft_res) )

            try:
                start_time = row['TATZEIT_ANFANG_STUNDE'].strip()
                padded_start_time = pad_time(start_time)
                property = BLNAL.hasStartTime
                graph.add( (theft_res, property, Literal(padded_start_time, datatype=XSD.time)) )
            except ValueError as e:
                LOG.warning(f" '{start_time}' is not a valid time string, leaving {property} empty: {e}")

            try:
                end_date = row['TATZEIT_ENDE_DATUM'].strip()
                iso_start_date = convert_german_date(end_date)
                property = BLNAL.hasEndDate
                graph.add( (theft_res, property, Literal(iso_start_date, datatype=XSD.date)) )
            except ValueError as e:
                LOG.warning(f" '{end_date}' is not a valid date string, leaving {property} empty: {e}")

            try:
                end_time = row['TATZEIT_ENDE_STUNDE'].strip()
                padded_end_time = pad_time(end_time)
                property = BLNAL.hasEndTime
                graph.add( (theft_res, property, Literal(padded_end_time, datatype=XSD.time)) )
            except ValueError as e:
                LOG.warning(f" '{end_time}' is not a valid time string, leaving {property} empty: {e}")

            lor_string = row['LOR'].strip()
            lor_res = LOR[f'plr_{lor_string}']
            graph.add( (theft_res, LORVOC.lorRef, lor_res) )

            damages = row['SCHADENSHOEHE']
            graph.add( (theft_res, CRIMEVOC.hasAmountOfDamage, Literal(damages, datatype=XSD.int)) )

            try:
                attempted = row['VERSUCH'].strip()
                property = CRIMEVOC.wasAttempted
                graph.add( (theft_res, property, Literal(booleanize(attempted, "Ja", "Nein"), datatype=XSD.boolean)) )
            except ValueError as e:
                LOG.warning(f" '{attempted}' cannot be converted to a boolean, leaving {property} empty: {e}")

            try:
                crime_type = row["DELIKT"].strip()
                crime_code = CRIME_TYPE_MAPPING[crime_type]
                property = CRIMEVOC.hasCrimeType
                graph.add( (theft_res, property, CRIMEVOC[crime_code]) )
            except KeyError as e:
                LOG.warning(f" '{crime_type}' not found in crime type mapping: {e}")

            way_of_entry = row["EINDRINGEN_IN_KFZ"].strip()
            try:
                property = TFVVOC.hasWayOfEntry
                woe_id = create_slug(way_of_entry)
                woe_res = TFVWOE[woe_id]
                graph.add( (woe_res, RDF.type, TFVVOC.WayOfEntry) )
                graph.add( (woe_res, RDFS.label, Literal(way_of_entry, lang='de')) )
                graph.add( (woe_res, RDFS.comment, Literal(f"Die verschiedenen Arten des Eindringens in KfZ werden momentan ad-hoc beim Konvertieren der Quelldaten erzeugt, und sind daher nicht Teil des Vokabulars [tfvvoc]({TFVVOC}).", lang="de")) )
                graph.add( (theft_res, property, woe_res) )
            except ValueError as e:
                LOG.warning(f" Keine Information für EINDRINGEN_IN_KFZ: {e}")

            stolen_goods = row["ERLANGTES_GUT"].strip()
            try:
                property = TFVVOC.hasStolenGoods
                goods = parse_stolen_goods(stolen_goods)
                for good in goods:
                    goods_id = create_slug(good)
                    goods_res = TFVGOODS[goods_id]
                    graph.add( (goods_res, RDF.type, TFVVOC.TypeOfStolenGoods) )
                    graph.add( (goods_res, RDFS.label, Literal(good, lang="de")) )
                    graph.add( (goods_res, RDFS.comment, Literal(f"Die verschiedenen Arten von Diebesgut werden momentan ad-hoc beim Konvertieren der Quelldaten erzeugt, und sind daher nicht Teil des Vokabulars [tfvvoc]({TFVVOC}).", lang="de")) )
                    graph.add( (theft_res, TFVVOC.hasStolenGoods, goods_res) )
            except ValueError as e:
                LOG.warning(f" {e}")

    graph.bind('blnal', BLNAL)
    graph.bind('cube', CUBE)
    graph.bind('tfv', TFV)
    graph.bind('tfvtheft', TFVTHEFT)
    graph.bind('tfvgoods', TFVGOODS)
    graph.bind('tfvset', TFVSET)
    graph.bind('tfvvoc', TFVVOC)
    graph.bind('tfvwoe', TFVWOE)
    graph.bind('crimevoc', CRIMEVOC)
    graph.bind('lor', LOR)
    graph.bind('lorvoc', LORVOC)

    # Write Turtle to stdout
    print(graph.serialize(format="turtle"))
    


if __name__ == "__main__":
    main()