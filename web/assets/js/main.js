// Entry point: pick the data source from config.js and start the board.
import { API_BASE } from "../../config.js";
import { chooseSource } from "./api.js";
import { start } from "./app.js";

start({ source: chooseSource({ API_BASE }) });
