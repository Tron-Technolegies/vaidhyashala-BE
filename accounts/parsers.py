from rest_framework.parsers import JSONParser
from rest_framework.exceptions import ParseError


class JSONObjectParser(JSONParser):

    def parse(self, stream, media_type=None, parser_context=None):

        data = super().parse(
            stream,
            media_type=media_type,
            parser_context=parser_context
        )

        if not isinstance(data, dict):

            raise ParseError(
                "Request body must be a valid JSON object."
            )

        return data